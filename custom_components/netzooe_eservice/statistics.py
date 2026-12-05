# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Statistics of the hourly energy of the meter points and energy communities for the energy dashboard."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from datetime import datetime
from datetime import timedelta
from functools import partial
from typing import TYPE_CHECKING
from typing import Any
from typing import Literal
from typing import NamedTuple
from typing import Protocol

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticData
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.models import StatisticMetaData
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.components.recorder.statistics import get_last_statistics
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.const import UnitOfEnergy
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify
from homeassistant.util.unit_conversion import EnergyConverter
from netzooe_eservice_api.constants import Granularity
from netzooe_eservice_api.constants import ProfileType
from netzooe_eservice_api.constants import ProfileValueStatus

from .const import DOMAIN
from .const import ENERGY_COMMUNITY_PROFILE_TYPES
from .const import MAX_STATISTICS_HISTORY_REQUESTS
from .const import MAX_STATISTICS_REQUESTS
from .const import METER_POINT_DEVICE_TYPES
from .const import STATISTICS_DAYS
from .const import STATISTICS_DIRECTIONS
from .const import STATISTICS_HISTORY_PAGE_DAYS
from .const import STATISTICS_TOLERANCE
from .util import DateRange
from .util import async_gather_limited
from .util import short_device_id

if TYPE_CHECKING:
    from collections.abc import Callable

    from homeassistant.components.recorder.statistics import StatisticsRow
    from homeassistant.core import HomeAssistant

    from .coordinator import MeterPoint
    from .coordinator import Timeslice

# Start of every hour of a day with its energy in kWh.
type HourlyValues = list[tuple[datetime, float]]
# Day with the items of its profile, each with the type and the single values.
type LoadedDay = tuple[date, list[dict[str, Any]]]
# Value and status of every profile type by its local day.
type DailyValues = dict[str, dict[date, tuple[float, str]]]
# Hourly energy of every written day by the statistic ID.
type WrittenDays = dict[str, dict[date, HourlyValues]]


class ProfileFetcher(Protocol):
    """Fetches the profile items of a statistics source from the portal."""

    async def __call__(self, date_range: DateRange, /, *, granularity: Granularity) -> list[dict[str, Any]]:
        """Return the profile items of the days, each with its type and its single values in the given resolution."""


@dataclass(frozen=True, kw_only=True)
class StatisticSeries:
    """Statistic whose energy is the values of a profile type minus those of another one."""

    statistic_id: str
    # Key of the name in the translations of the category `common`, the name ends with the device name.
    translation_key: str
    device_name: str
    added: ProfileType
    subtracted: ProfileType | None = None

    @property
    def profile_types(self) -> list[str]:
        """Return the profile types the statistic is calculated from."""
        return [profile_type.value for profile_type in (self.added, self.subtracted) if profile_type is not None]

    @property
    def signs(self) -> dict[str, int]:
        """Return the sign of every profile type the statistic is calculated from."""
        return {self.added.value: 1} | ({self.subtracted.value: -1} if self.subtracted is not None else {})

    def has_values(self, items: list[dict[str, Any]], /) -> bool:
        """Return whether the profile items have values of the statistic, e.g. not for days with only daily values."""
        return any(item.get("profileValues") for item in items if item["type"] in self.signs)


class Share(NamedTuple):
    """Statistic of an energy community share and the days it can have values."""

    statistic_id: str
    days: DateRange


@dataclass(frozen=True, kw_only=True)
class SupplierStatistic:
    """Statistic of the energy of the supplier: the energy of a meter point minus all energy community shares."""

    statistic_id: str
    # Key of the name in the translations of the category `common`, the name ends with the device name.
    translation_key: str
    device_name: str
    # Statistic of the energy of the meter point.
    total: str
    shares: tuple[Share, ...]

    def statistic_ids(self, day: date, /) -> list[str]:
        """Return the statistic of the meter point and those of the shares that can have values on the day."""
        return [
            self.total,
            *(share.statistic_id for share in self.shares if share.days.date_from <= day <= share.days.date_to),
        ]


# Statistic that is written with a name.
type Statistic = StatisticSeries | SupplierStatistic


@dataclass(frozen=True, kw_only=True)
class StatisticsSource:
    """Profile of a meter point or an energy community with the statistics calculated from it."""

    # MPAN of the meter point, the days of all its sources are loaded together.
    group: str
    # Days with profile data.
    days: DateRange
    fetch: ProfileFetcher
    series: tuple[StatisticSeries, ...]
    # Day whose quarter-hour values are already loaded, e.g. by a request for the sensors.
    loaded_day: LoadedDay | None = None
    # Statistic of the supplier, calculated after all sources are imported.
    supplier: SupplierStatistic | None = None

    @property
    def statistics(self) -> tuple[Statistic, ...]:
        """Return the statistics of the source, with the one of the supplier."""
        return (*self.series, *((self.supplier,) if self.supplier is not None else ()))

    @classmethod
    def for_meter_point(
        cls,
        meter_point: MeterPoint,
        days: DateRange,
        /,
        *,
        fetch: ProfileFetcher,
        loaded_day: LoadedDay,
        energy_communities: list[StatisticsSource],
    ) -> StatisticsSource:
        """Return the source of the L1 statistic of a meter point, e.g. `netzooe_eservice:at00…1_import`.

        With energy communities, the meter point also gets the statistic of the supplier, e.g.
        `netzooe_eservice:at00…1_supplier_import`.
        """
        synth_profile: str = meter_point.pod["synthProfile"]
        direction: str = STATISTICS_DIRECTIONS[METER_POINT_DEVICE_TYPES[synth_profile]]
        statistic_id: str = f"{DOMAIN}:{slugify(meter_point.mpan)}_{direction}"
        device_name: str = f"{synth_profile} ({short_device_id(meter_point.mpan)})"

        return cls(
            group=meter_point.mpan,
            days=days,
            fetch=fetch,
            series=(
                StatisticSeries(
                    statistic_id=statistic_id,
                    translation_key=f"statistic_{direction}",
                    device_name=device_name,
                    added=ProfileType.ACTIVE_CURRENT,
                ),
            ),
            loaded_day=loaded_day,
            supplier=SupplierStatistic(
                statistic_id=f"{DOMAIN}:{slugify(meter_point.mpan)}_supplier_{direction}",
                translation_key=f"statistic_supplier_{direction}",
                device_name=device_name,
                total=statistic_id,
                shares=tuple(
                    Share(statistic_id=series.statistic_id, days=source.days)
                    for source in energy_communities
                    for series in source.series
                ),
            )
            if energy_communities
            else None,
        )

    @classmethod
    def for_energy_community(
        cls,
        device_key: str,
        timeslices: list[Timeslice],
        /,
        *,
        fetch: ProfileFetcher,
    ) -> StatisticsSource:
        """Return the source of the statistic of the share of an energy community device.

        The ID starts with the key of the device, e.g. `netzooe_eservice:at00…1_cc100001_energy_community_import`.
        """
        meter_point: MeterPoint = timeslices[0].meter_point
        synth_profile: str = meter_point.pod["synthProfile"]
        direction: str = STATISTICS_DIRECTIONS[METER_POINT_DEVICE_TYPES[synth_profile]]
        added, subtracted = ENERGY_COMMUNITY_PROFILE_TYPES[direction]["energy_community"]
        # The same name as the device of the energy community.
        device_name: str = (
            f"{synth_profile}: {timeslices[0].data['energyCommunityName']} ({short_device_id(meter_point.mpan)})"
        )

        return cls(
            group=meter_point.mpan,
            days=DateRange(
                min(timeslice.available.date_from for timeslice in timeslices),
                max(timeslice.available.date_to for timeslice in timeslices),
            ),
            fetch=fetch,
            series=(
                StatisticSeries(
                    statistic_id=f"{DOMAIN}:{slugify(device_key)}_energy_community_{direction}",
                    translation_key=f"statistic_energy_community_{direction}",
                    device_name=device_name,
                    added=added,
                    subtracted=subtracted,
                ),
            ),
        )


@dataclass(frozen=True, kw_only=True)
class SourcePlan:
    """Days of a source to write, with their values of the portal and the statistics."""

    source: StatisticsSource
    days: list[date]
    daily: DailyValues
    existing: dict[str, dict[date, HourlyValues]]
    # Quarter-hour values by the day, completed with the loaded days before the statistics are written.
    loaded: dict[date, list[dict[str, Any]]]
    # Days without hourly statistics or whose daily value changed.
    needed: set[date]


@dataclass(kw_only=True)
class StatisticHistory:
    """Days of a statistic before the last days, updated with every write."""

    # First day with statistics rows or whose daily values were requested.
    first_day: date
    # First day of the last days, the older days are the history.
    end: date
    # Days with only their daily value in a row at midnight.
    daily_days: set[date]


class EnergyStatistics:
    """Imports the hourly energy of the profiles as external statistics for the energy dashboard."""

    def __init__(self, hass: HomeAssistant, /, *, history: bool) -> None:
        """Initialize the statistics, with the history they also cover the days before the last 30 days."""
        self.hass: HomeAssistant = hass
        self.history: bool = history
        # History of every statistic by its ID, read once from the recorder.
        self._histories: dict[str, StatisticHistory] = {}

    async def async_import(self, sources: list[StatisticsSource], /) -> None:
        """Rewrite the statistics of the last days of all sources, then those of the suppliers.

        Every day gets the hourly sums of its quarter-hour values, or its daily value at midnight until they are
        loaded. The statistics of the suppliers are calculated from the written days.

        With the history, the older days with only a daily value also get their quarter-hour values after the last
        days, and at last the days before the first day of every statistic get their daily values.
        """
        # The reads wait for the writes of an earlier update, e.g. one cancelled by a reload, so they see its raised
        # sums. Before the recorder is ready, it does not write until Home Assistant has started, which waits for the
        # setup of the integration, and there is no earlier update yet.
        if get_instance(self.hass).async_recorder_ready.is_set():
            await get_instance(self.hass).async_block_till_done()
        plans: list[SourcePlan] = [plan for source in sources if (plan := await self._async_plan(source)) is not None]

        if self.history:
            for plan in plans:
                await self._async_load_history(plan)

        requests: list[tuple[SourcePlan, date]] = self._requests(plans)

        for (plan, day), items in zip(
            requests,
            await async_gather_limited(
                partial(plan.source.fetch, DateRange(day, day), granularity=Granularity.QUARTER_OF_AN_HOUR)
                for plan, day in requests
            ),
            strict=True,
        ):
            plan.loaded[day] = items

        written: WrittenDays = {}

        for plan in plans:
            await self._async_write_plan(plan, written)

        for source in sources:
            if source.supplier is not None:
                await self._async_write_supplier(source.supplier, written)

        if self.history:
            await self._async_write_older_days(plans)

    async def _async_plan(self, source: StatisticsSource, /) -> SourcePlan | None:
        """Return the days of the last 30 days of a source to write, or `None` without days.

        The last days are left out while a value of the portal is missing or not complete.
        """
        # The portal has no values for today.
        last_day: date = min(source.days.date_to, dt_util.now().date() - timedelta(days=1))
        first_day: date = max(source.days.date_from, last_day - timedelta(days=STATISTICS_DAYS - 1))

        if first_day > last_day:
            return None

        profile_types: set[str] = {profile_type for series in source.series for profile_type in series.profile_types}
        daily: DailyValues = self._daily_values(
            await source.fetch(DateRange(first_day, last_day), granularity=Granularity.DAY),
        )
        days: list[date] = self._complete_days(
            DateRange(first_day, last_day).days(),
            daily,
            profile_types=profile_types,
        )

        if not days:
            return None

        start: datetime = dt_util.start_of_local_day(days[0])
        end: datetime = dt_util.start_of_local_day(days[-1] + timedelta(days=1))
        existing: dict[str, dict[date, HourlyValues]] = {
            series.statistic_id: await self._async_hourly_statistics(series.statistic_id, start, end)
            for series in source.series
        }
        loaded: dict[date, list[dict[str, Any]]] = dict([source.loaded_day]) if source.loaded_day else {}

        return SourcePlan(
            source=source,
            days=days,
            daily=daily,
            existing=existing,
            loaded=loaded,
            needed={
                day
                for day in days
                if day not in loaded
                and any(
                    self._needs_quarter_hours(
                        existing[series.statistic_id].get(day),
                        self._series_daily_value(series, daily, day),
                    )
                    for series in source.series
                )
            },
        )

    async def _async_load_history(self, plan: SourcePlan, /) -> None:
        """Read the history of the statistics of a source once, its older days with only a daily value are needed."""
        for statistic in plan.source.statistics:
            if statistic.statistic_id not in self._histories:
                self._histories[statistic.statistic_id] = await self._async_read_history(
                    statistic.statistic_id,
                    plan.source.days.date_from,
                    plan.days[0],
                )

            self._histories[statistic.statistic_id].end = plan.days[0]

        plan.needed.update(
            day
            for series in plan.source.series
            for day in self._histories[series.statistic_id].daily_days
            if day < plan.days[0]
        )

    async def _async_read_history(self, statistic_id: str, first_day: date, end: date, /) -> StatisticHistory:
        """Return the history of a statistic from its rows between the first day of the source and the end."""
        rows_per_day: dict[date, int] = {}
        page_start: date = first_day

        while page_start < end:
            page_end: date = min(end, page_start + timedelta(days=STATISTICS_HISTORY_PAGE_DAYS))
            rows_per_day |= {
                day: len(hourly)
                for day, hourly in (
                    await self._async_hourly_statistics(
                        statistic_id,
                        dt_util.start_of_local_day(page_start),
                        dt_util.start_of_local_day(page_end),
                    )
                ).items()
            }
            page_start = page_end

        return StatisticHistory(
            first_day=min(rows_per_day, default=end),
            end=end,
            daily_days={day for day, rows in rows_per_day.items() if rows == 1},
        )

    @classmethod
    def _requests(cls, plans: list[SourcePlan], /) -> list[tuple[SourcePlan, date]]:
        """Return the days whose quarter-hour values are loaded in this update.

        The newest days come first, each day of all sources of a meter point together, so its supplier statistic gets
        hourly values with them.
        """
        return cls._newest_first(
            [(plan, day) for plan in plans for day in plan.needed],
            day=lambda day: day,
            limit=MAX_STATISTICS_REQUESTS,
        )

    @staticmethod
    def _newest_first[T](
        requests: list[tuple[SourcePlan, T]],
        /,
        *,
        day: Callable[[T], date],
        limit: int,
    ) -> list[tuple[SourcePlan, T]]:
        """Return the first requests, the newest days first, the requests of a meter point on a day together."""
        groups: list[str] = list(dict.fromkeys(plan.source.group for plan, _request in requests))
        return sorted(
            requests,
            key=lambda request: (-day(request[1]).toordinal(), groups.index(request[0].source.group)),
        )[:limit]

    async def _async_write_plan(self, plan: SourcePlan, written: WrittenDays, /) -> None:
        """Write the statistics of the days of a source, ``written`` gets their hourly energy.

        Older days of the history are written one by one, each ends with the same sum as before.
        """
        start: datetime = dt_util.start_of_local_day(plan.days[0])

        for series in plan.source.series:
            older_days: list[date] = sorted(day for day in plan.loaded if day < plan.days[0])
            # A day without quarter-hour values keeps the energy of its row, read before the series is written.
            daily_values: dict[date, float | None] = {
                day: await self._async_older_value(series.statistic_id, day, {})
                for day in older_days
                if not series.has_values(plan.loaded[day])
            }
            written[series.statistic_id] = {
                day: self._day_statistics(
                    day,
                    series,
                    loaded=plan.loaded.get(day),
                    existing=plan.existing[series.statistic_id].get(day),
                    daily_value=self._series_daily_value(series, plan.daily, day),
                )
                for day in plan.days
            }
            await self._async_write_series(series, start, list(written[series.statistic_id].values()))

            for day in older_days:
                written[series.statistic_id][day] = self._hourly_values(
                    day,
                    series,
                    plan.loaded[day],
                    daily_value=daily_values.get(day),
                )
                await self._async_write_series(
                    series,
                    dt_util.start_of_local_day(day),
                    [written[series.statistic_id][day]],
                )

            self._remember_days(series.statistic_id, written[series.statistic_id])

    def _remember_days(self, statistic_id: str, days: dict[date, HourlyValues], /) -> None:
        """Remember the written days of a statistic in its history, if it has one."""
        history: StatisticHistory | None = self._histories.get(statistic_id)

        if history is None:
            return

        for day, hourly in days.items():
            if len(hourly) == 1:
                history.daily_days.add(day)
            else:
                history.daily_days.discard(day)

    @staticmethod
    def _daily_values(items: list[dict[str, Any]], /) -> DailyValues:
        """Return the value and status of every profile type by its local day."""
        daily: DailyValues = defaultdict(dict)

        for item in items:
            for value in item.get("profileValues", []):
                day: date = dt_util.as_local(datetime.fromisoformat(value["datetime"])).date()
                daily[item["type"]][day] = (value["value"], value.get("status", ""))

        return daily

    @staticmethod
    def _complete_days(days: list[date], daily: DailyValues, /, *, profile_types: set[str]) -> list[date]:
        """Return the days without the last ones whose value of a profile type is missing or not complete."""
        while days and not EnergyStatistics._is_complete(daily, days[-1], profile_types=profile_types):
            days = days[:-1]

        return days

    @staticmethod
    def _is_complete(daily: DailyValues, day: date, /, *, profile_types: set[str] | list[str]) -> bool:
        """Return whether the portal has a complete value of every profile type on the day."""
        return all(
            daily[profile_type].get(day, (0.0, ProfileValueStatus.MISSING.value))[1] != ProfileValueStatus.MISSING.value
            for profile_type in profile_types
        )

    async def _async_hourly_statistics(
        self,
        statistic_id: str,
        start: datetime,
        end: datetime,
        /,
    ) -> dict[date, HourlyValues]:
        """Return the hourly energy of the statistics in the time range, grouped by the local day."""
        rows: dict[str, list[StatisticsRow]] = await self._async_rows(statistic_id, start, end, types={"change"})
        hourly: dict[date, HourlyValues] = defaultdict(list)

        for row in rows.get(statistic_id, []):
            hour: datetime = dt_util.utc_from_timestamp(row["start"])
            hourly[dt_util.as_local(hour).date()].append((hour, row.get("change") or 0.0))

        return hourly

    async def _async_rows(
        self,
        statistic_id: str,
        start: datetime,
        end: datetime,
        /,
        *,
        types: set[Literal["change", "sum"]],
    ) -> dict[str, list[StatisticsRow]]:
        """Return the hourly statistics rows of a statistic in the time range."""
        return await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            start,
            end,
            {statistic_id},
            "hour",
            None,
            types,
        )

    @staticmethod
    def _needs_quarter_hours(existing: HourlyValues | None, daily_value: float | None, /) -> bool:
        """Return whether a day with a daily value has no hourly statistics or its daily value differs from them."""
        if daily_value is None:
            return False

        # A day with only its daily value has a single row at midnight.
        if existing is None or len(existing) <= 1:
            return True

        return abs(sum(value for _hour, value in existing) - daily_value) > STATISTICS_TOLERANCE

    @staticmethod
    def _series_daily_value(series: StatisticSeries, daily: DailyValues, day: date, /) -> float | None:
        """Return the daily value of a statistic, or `None` if the portal has no value of the day."""
        added: tuple[float, str] | None = daily[series.added.value].get(day)

        if added is None:
            return None

        subtracted: tuple[float, str] | None = (
            daily[series.subtracted.value].get(day) if series.subtracted is not None else None
        )
        return added[0] - (subtracted[0] if subtracted else 0.0)

    async def _async_write_supplier(self, supplier: SupplierStatistic, written: WrittenDays, /) -> None:
        """Write the energy of the supplier on the written days of the meter point.

        The days end before the first one whose share of an energy community with values on that day is not written.
        The older days of the history are written after them.
        """
        history: StatisticHistory | None = self._histories.get(supplier.statistic_id)
        days: dict[date, HourlyValues] = {}

        for day, total in sorted(written.get(supplier.total, {}).items()):
            if history is not None and day < history.end:
                continue

            shares: list[HourlyValues | None] = [
                written.get(statistic_id, {}).get(day) for statistic_id in supplier.statistic_ids(day)[1:]
            ]
            complete_shares: list[HourlyValues] = [share for share in shares if share is not None]

            if len(complete_shares) < len(shares):
                break

            days[day] = self._supplier_day(day, total, complete_shares)

        if days:
            await self._async_write_series(supplier, dt_util.start_of_local_day(min(days)), list(days.values()))
            self._remember_days(supplier.statistic_id, days)

        if history is not None:
            await self._async_write_supplier_history(supplier, history, written)

    async def _async_write_supplier_history(
        self,
        supplier: SupplierStatistic,
        history: StatisticHistory,
        written: WrittenDays,
        /,
    ) -> None:
        """Write the hourly energy of the supplier on the older days whose statistics all have hourly values."""
        for day in sorted(day for day in history.daily_days if day < history.end):
            statistic_ids: list[str] = supplier.statistic_ids(day)

            if not all(self._has_hourly_values(statistic_id, day, written) for statistic_id in statistic_ids):
                continue

            values: list[HourlyValues] = [
                written[statistic_id][day]
                if day in written.get(statistic_id, {})
                else await self._async_day_statistics(statistic_id, day)
                for statistic_id in statistic_ids
            ]

            # A share without rows on the day, e.g. without a value of the portal, has no energy.
            hourly: HourlyValues = self._supplier_day(day, values[0], values[1:])
            await self._async_write_series(supplier, dt_util.start_of_local_day(day), [hourly])
            self._remember_days(supplier.statistic_id, {day: hourly})

    async def _async_day_statistics(self, statistic_id: str, day: date, /) -> HourlyValues:
        """Return the hourly energy of the statistics rows of a day."""
        return (
            await self._async_hourly_statistics(
                statistic_id,
                dt_util.start_of_local_day(day),
                dt_util.start_of_local_day(day + timedelta(days=1)),
            )
        ).get(day, [])

    def _has_hourly_values(self, statistic_id: str, day: date, written: WrittenDays, /) -> bool:
        """Return whether a statistic has hourly values on a day of its history, written now or before."""
        if day in written.get(statistic_id, {}):
            return len(written[statistic_id][day]) > 1

        history: StatisticHistory | None = self._histories.get(statistic_id)
        return history is not None and history.first_day <= day and day not in history.daily_days

    @staticmethod
    def _supplier_day(day: date, total: HourlyValues, shares: list[HourlyValues], /) -> HourlyValues:
        """Return the hourly energy of the meter point minus the shares, or the daily difference at midnight.

        A day with only a daily value of the meter point or of a share gets the difference of the daily values.
        """
        if len(total) > 1 and all(len(share) != 1 for share in shares):
            hourly: dict[datetime, float] = dict(total)

            for share in shares:
                for hour, value in share:
                    hourly[hour] = hourly.get(hour, 0.0) - value

            return list(hourly.items())

        return [
            (
                EnergyStatistics._midnight(day),
                sum(value for _hour, value in total) - sum(value for share in shares for _hour, value in share),
            ),
        ]

    @staticmethod
    def _midnight(day: date, /) -> datetime:
        """Return the start of a local day in UTC, the start of its first row."""
        return dt_util.as_utc(dt_util.start_of_local_day(day))

    async def _async_write_older_days(self, plans: list[SourcePlan], /) -> None:
        """Write the daily values of up to 30 days before the first day of every statistic, the newest days first.

        The new days start with the sum 0, the sums of the later rows are raised by their energy. The writes come after
        all reads, so no read sees a raise that is not done yet.
        """
        requests: list[tuple[SourcePlan, DateRange]] = self._older_requests(plans)
        older: dict[str, dict[date, float]] = {}

        for (plan, days), items in zip(
            requests,
            await async_gather_limited(
                partial(plan.source.fetch, days, granularity=Granularity.DAY) for plan, days in requests
            ),
            strict=True,
        ):
            daily: DailyValues = self._daily_values(items)

            for series in plan.source.series:
                older[series.statistic_id] = {
                    day: value
                    for day in days.days()
                    if (value := self._older_daily_value(series, daily, day)) is not None
                }

        first_days: dict[str, date] = {
            series.statistic_id: days.date_from for plan, days in requests for series in plan.source.series
        }

        for plan in plans:
            if plan.source.supplier is not None:
                first_day, older[plan.source.supplier.statistic_id] = await self._async_supplier_older_days(
                    plan.source.supplier,
                    plan.source.days.date_from,
                    older,
                    first_days,
                )
                first_days[plan.source.supplier.statistic_id] = first_day

        for plan in plans:
            for series in plan.source.statistics:
                if series.statistic_id in first_days:
                    await self._async_prepend(series, older[series.statistic_id], first_days[series.statistic_id])

    def _older_requests(self, plans: list[SourcePlan], /) -> list[tuple[SourcePlan, DateRange]]:
        """Return the days before the first day of the sources whose daily values are loaded in this update."""
        requests: list[tuple[SourcePlan, DateRange]] = []

        for plan in plans:
            first_day: date = min(self._histories[series.statistic_id].first_day for series in plan.source.series)

            if first_day > plan.source.days.date_from:
                requests.append(
                    (
                        plan,
                        DateRange(
                            max(plan.source.days.date_from, first_day - timedelta(days=STATISTICS_DAYS)),
                            first_day - timedelta(days=1),
                        ),
                    ),
                )

        return self._newest_first(requests, day=lambda days: days.date_to, limit=MAX_STATISTICS_HISTORY_REQUESTS)

    @classmethod
    def _older_daily_value(cls, series: StatisticSeries, daily: DailyValues, day: date, /) -> float | None:
        """Return the daily value of a statistic, or `None` if a value of the portal is missing or not complete."""
        if not cls._is_complete(daily, day, profile_types=series.profile_types):
            return None

        return cls._series_daily_value(series, daily, day)

    async def _async_supplier_older_days(
        self,
        supplier: SupplierStatistic,
        date_from: date,
        older: dict[str, dict[date, float]],
        first_days: dict[str, date],
        /,
    ) -> tuple[date, dict[date, float]]:
        """Return the new first day of the supplier and the daily energy of the days before its first day.

        The days go back up to 30 days and end after the last day whose values of the meter point or of a share are
        not loaded yet. The values come from the new days or from the statistics rows.
        """
        history: StatisticHistory = self._histories[supplier.statistic_id]
        lower: date = max(date_from, history.first_day - timedelta(days=STATISTICS_DAYS))
        days: dict[date, float] = {}
        day: date = history.first_day

        while day > lower:
            previous: date = day - timedelta(days=1)
            statistic_ids: list[str] = supplier.statistic_ids(previous)

            # The days of a statistic before its first day are loaded later.
            if any(
                statistic_id not in self._histories
                or previous < first_days.get(statistic_id, self._histories[statistic_id].first_day)
                for statistic_id in statistic_ids
            ):
                break

            values: list[float | None] = [
                await self._async_older_value(statistic_id, previous, older) for statistic_id in statistic_ids
            ]

            # A day without a value of the meter point gets no value of the supplier, a share without one has no energy.
            if values[0] is not None:
                days[previous] = values[0] - sum(value or 0.0 for value in values[1:])

            day = previous

        return day, days

    async def _async_older_value(
        self, statistic_id: str, day: date, older: dict[str, dict[date, float]], /
    ) -> float | None:
        """Return the energy of a statistic on a day of the new days or of its statistics rows."""
        if day in older.get(statistic_id, {}):
            return older[statistic_id][day]

        hourly: HourlyValues = await self._async_day_statistics(statistic_id, day)
        return sum(value for _hour, value in hourly) if hourly else None

    async def _async_prepend(self, series: Statistic, days: dict[date, float], first_day: date, /) -> None:
        """Write the daily energy of days before the first day of a statistic and raise the sums of the later rows."""
        history: StatisticHistory = self._histories[series.statistic_id]

        if days:
            start: datetime = dt_util.start_of_local_day(min(days))
            await self._async_write_series(
                series,
                start,
                [[(self._midnight(day), value)] for day, value in sorted(days.items())],
                base=0.0,
            )
            get_instance(self.hass).async_adjust_statistics(
                series.statistic_id,
                dt_util.start_of_local_day(history.first_day),
                sum(days.values()),
                UnitOfEnergy.KILO_WATT_HOUR,
            )
            history.daily_days.update(days)

        history.first_day = first_day

    async def _async_write_series(
        self,
        series: Statistic,
        start: datetime,
        days: list[HourlyValues],
        /,
        *,
        base: float | None = None,
    ) -> None:
        """Write the hourly energy of the days of a statistic.

        The sums start with the base, or continue the sum of the last row before the start.
        """
        total: float = base if base is not None else await self._async_sum_before(series.statistic_id, start)
        statistics: list[StatisticData] = []

        for hourly in days:
            for hour, value in hourly:
                total += value
                statistics.append(StatisticData(start=hour, sum=total))

        async_add_external_statistics(
            self.hass,
            self._statistic_metadata(series, name=await self._async_statistic_name(series)),
            statistics,
        )

    async def _async_statistic_name(self, series: Statistic, /) -> str:
        """Return the name of a statistic in the language of Home Assistant, e.g. `Statistic grid import - Haushalt`.

        The names start with the same word, so the statistics are easy to find in the energy dashboard.
        """
        translations: dict[str, str] = await async_get_translations(
            self.hass,
            self.hass.config.language,
            "common",
            {DOMAIN},
        )
        return translations[f"component.{DOMAIN}.common.{series.translation_key}"].format(
            device_name=series.device_name,
        )

    async def _async_sum_before(self, statistic_id: str, start: datetime, /) -> float:
        """Return the sum of the last statistics row before the start, or 0 without one."""
        rows: dict[str, list[StatisticsRow]] = await self._async_rows(
            statistic_id,
            start - timedelta(days=STATISTICS_DAYS),
            start,
            types={"sum"},
        )

        if not rows.get(statistic_id):
            # Without rows shortly before the start, e.g. after a long outage, continue from the last row.
            rows = await get_instance(self.hass).async_add_executor_job(
                lambda: get_last_statistics(self.hass, 1, statistic_id, convert_units=True, types={"sum"}),
            )

        before: list[StatisticsRow] = [row for row in rows.get(statistic_id, []) if row["start"] < start.timestamp()]
        return (before[-1].get("sum") or 0.0) if before else 0.0

    @staticmethod
    def _statistic_metadata(series: Statistic, /, *, name: str) -> StatisticMetaData:
        """Return the metadata of a statistic."""
        return StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=name,
            source=DOMAIN,
            statistic_id=series.statistic_id,
            unit_class=EnergyConverter.UNIT_CLASS,
            unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        )

    @classmethod
    def _day_statistics(
        cls,
        day: date,
        series: StatisticSeries,
        /,
        *,
        loaded: list[dict[str, Any]] | None,
        existing: HourlyValues | None,
        daily_value: float | None,
    ) -> HourlyValues:
        """Return the hourly energy of a day from its quarter-hour values, its statistics or its daily value."""
        if loaded is not None:
            return cls._hourly_values(day, series, loaded, daily_value=daily_value)

        if existing is not None and (len(existing) > 1 or daily_value is None):
            return existing

        return [(cls._midnight(day), daily_value)] if daily_value is not None else []

    @staticmethod
    def _hourly_values(
        day: date,
        series: StatisticSeries,
        items: list[dict[str, Any]],
        /,
        *,
        daily_value: float | None,
    ) -> HourlyValues:
        """Return the energy of a statistic in every hour of the local day, also of hours without values.

        Without quarter-hour values of the portal, the daily value is the energy of the first hour.
        """
        hour: datetime = EnergyStatistics._midnight(day)
        end: datetime = EnergyStatistics._midnight(day + timedelta(days=1))
        sums: dict[datetime, float] = {}

        while hour < end:
            sums[hour] = 0.0
            hour += timedelta(hours=1)

        if daily_value is not None and not series.has_values(items):
            sums[EnergyStatistics._midnight(day)] = daily_value

        for item in items:
            # Other profile types of the items do not count.
            sign: int = series.signs.get(item["type"], 0)

            for value in item.get("profileValues", []):
                # The values start at full quarter-hours in UTC, the start of their hour is the same in local time.
                start: datetime = dt_util.as_utc(datetime.fromisoformat(value["datetime"])).replace(minute=0)

                if start in sums:
                    sums[start] += sign * value["value"]

        return list(sums.items())
