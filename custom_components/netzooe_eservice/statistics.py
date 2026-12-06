# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Statistics of the hourly energy of the meter points and energy communities for the energy dashboard."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from dataclasses import replace
from datetime import date
from datetime import datetime
from datetime import timedelta
from functools import partial
from typing import TYPE_CHECKING
from typing import Any
from typing import Literal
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


@dataclass(frozen=True, kw_only=True)
class Share:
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
        loaded_day: LoadedDay | None,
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
class SourceWindow:
    """Days of the last 30 days of a source whose values of the portal are complete, with the daily values."""

    source: StatisticsSource
    daily: DailyValues
    days: list[date]


@dataclass(frozen=True, kw_only=True)
class SourcePlan:
    """Days of a source to write, with their values of the portal and the statistics."""

    source: StatisticsSource
    days: list[date]
    daily: DailyValues
    existing: dict[str, dict[date, HourlyValues]]
    # Quarter-hour values by the day, completed with the loaded days before the statistics are written.
    loaded: dict[date, list[dict[str, Any]]]
    # Days without hourly statistics or whose daily value changed, and the days before the first day.
    needed: set[date]


@dataclass(kw_only=True)
class StatisticHistory:
    """Days of a statistic before the last days, updated with every write."""

    # First day with statistics rows, the older days are added before it.
    first_day: date
    # First day the history can reach, the day after an older day without quarter-hour values of the portal.
    start: date


class EnergyStatistics:
    """Imports the hourly energy of the profiles as external statistics for the energy dashboard."""

    def __init__(self, hass: HomeAssistant, /, *, complete_days_only: bool) -> None:
        """Initialize the statistics.

        With ``complete_days_only``, the last days of all statistics end at the last day that every source with
        profile data on it has complete.
        """
        self.hass: HomeAssistant = hass
        self._complete_days_only: bool = complete_days_only
        # History of every statistic by its ID, read once from the recorder.
        self._histories: dict[str, StatisticHistory] = {}

    async def async_import(self, sources: list[StatisticsSource], /) -> None:
        """Rewrite the statistics of the last days of all sources, then those of the suppliers.

        Only the quarter-hour values of the portal are imported: a day gets the hourly sums of its quarter-hour values
        when they are loaded, until then it has no statistics rows. The statistics of the suppliers are calculated from
        the written days.

        The days before the first day of every statistic are added after the last days, the newest days first, until
        the start of the profile data or a day without quarter-hour values.
        """
        # The reads wait for the writes of an earlier update, e.g. one cancelled by a reload, so they see its raised
        # sums. Before the recorder is ready, it does not write until Home Assistant has started, which waits for the
        # setup of the integration, and there is no earlier update yet.
        if get_instance(self.hass).async_recorder_ready.is_set():
            await get_instance(self.hass).async_block_till_done()
        windows: list[SourceWindow] = [await self._async_window(source) for source in sources]

        if self._complete_days_only:
            windows = self._complete_windows(windows)

        plans: list[SourcePlan] = [plan for window in windows if (plan := await self._async_plan(window)) is not None]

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

        for plan in plans:
            if plan.source.supplier is not None:
                await self._async_write_supplier(plan, plan.source.supplier, written)

        await self._async_write_older_days(plans, written)

    async def _async_window(self, source: StatisticsSource, /) -> SourceWindow:
        """Return the days of the last 30 days of a source, without the last ones whose value is not complete."""
        # The portal has no values for today.
        last_day: date = min(source.days.date_to, dt_util.now().date() - timedelta(days=1))
        first_day: date = max(source.days.date_from, last_day - timedelta(days=STATISTICS_DAYS - 1))

        if first_day > last_day:
            return SourceWindow(source=source, daily=defaultdict(dict), days=[])

        profile_types: set[str] = {profile_type for series in source.series for profile_type in series.profile_types}
        daily: DailyValues = self._daily_values(
            await source.fetch(DateRange(first_day, last_day), granularity=Granularity.DAY),
        )

        return SourceWindow(
            source=source,
            daily=daily,
            days=self._complete_days(DateRange(first_day, last_day).days(), daily, profile_types=profile_types),
        )

    @staticmethod
    def _complete_windows(windows: list[SourceWindow], /) -> list[SourceWindow]:
        """Return the windows without the last days that a source with profile data on them does not have complete.

        Only the last days are left out, so a source whose last days are never complete, e.g. of a revoked energy
        community, does not hold back the newer days of the others.
        """
        last_days: list[tuple[DateRange, date]] = [
            (window.source.days, window.days[-1] if window.days else date.min) for window in windows
        ]
        complete: list[SourceWindow] = []

        for window in windows:
            days: list[date] = window.days

            while days and any(
                source_days.date_from <= days[-1] <= source_days.date_to and last_day < days[-1]
                for source_days, last_day in last_days
            ):
                days = days[:-1]

            complete.append(replace(window, days=days))

        return complete

    async def _async_plan(self, window: SourceWindow, /) -> SourcePlan | None:
        """Return the days of the last 30 days of a source to write, or `None` without days."""
        source: StatisticsSource = window.source
        daily: DailyValues = window.daily
        days: list[date] = window.days

        if not days:
            return None

        start: datetime = dt_util.start_of_local_day(days[0])
        end: datetime = dt_util.start_of_local_day(days[-1] + timedelta(days=1))
        existing: dict[str, dict[date, HourlyValues]] = {
            statistic.statistic_id: await self._async_hourly_statistics(statistic.statistic_id, start, end)
            for statistic in source.statistics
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
        """Read the history of the statistics of a source once, the newest days before their first day are needed."""
        for statistic in plan.source.statistics:
            if statistic.statistic_id not in self._histories:
                self._histories[statistic.statistic_id] = StatisticHistory(
                    first_day=await self._async_first_day(
                        statistic.statistic_id, plan.source.days.date_from, plan.days[0]
                    ),
                    start=plan.source.days.date_from,
                )

        for series in plan.source.series:
            history: StatisticHistory = self._histories[series.statistic_id]
            plan.needed.update(
                DateRange(
                    max(history.start, history.first_day - timedelta(days=MAX_STATISTICS_REQUESTS)),
                    history.first_day - timedelta(days=1),
                ).days(),
            )

    async def _async_first_day(self, statistic_id: str, first_day: date, end: date, /) -> date:
        """Return the first day with statistics rows between the first day of the source and the end, or the end."""
        page_start: date = first_day

        while page_start < end:
            page_end: date = min(end, page_start + timedelta(days=STATISTICS_HISTORY_PAGE_DAYS))
            days: dict[date, HourlyValues] = await self._async_hourly_statistics(
                statistic_id,
                dt_util.start_of_local_day(page_start),
                dt_util.start_of_local_day(page_end),
            )

            if days:
                return min(days)

            page_start = page_end

        return end

    def _requests(self, plans: list[SourcePlan], /) -> list[tuple[SourcePlan, date]]:
        """Return the days whose quarter-hour values are loaded in this update.

        The last days of the current sources come first, the newest first. The other days follow by their rank, so a
        history that ended, e.g. before a smart meter, takes only a few requests until a day without quarter-hour values
        ends it again after a restart. Each day of all sources of a meter point comes together, so its supplier
        statistic gets hourly values with them.
        """
        groups: list[str] = list(dict.fromkeys(plan.source.group for plan in plans))
        # The last days of a source that ended before the last 30 days are older days too.
        ended: date = dt_util.now().date() - timedelta(days=STATISTICS_DAYS)
        return sorted(
            [(plan, day) for plan in plans for day in plan.needed],
            key=lambda request: (
                self._rank(request[0], request[1], ended=ended),
                -request[1].toordinal(),
                groups.index(request[0].source.group),
            ),
        )[:MAX_STATISTICS_REQUESTS]

    def _rank(self, plan: SourcePlan, day: date, /, *, ended: date) -> int:
        """Return the days from a day to the newer days of its statistic, 0 for the last days of a current source."""
        if day < plan.days[0]:
            return max((self._histories[series.statistic_id].first_day - day).days for series in plan.source.series)

        if plan.days[-1] < ended:
            return (plan.days[-1] - day).days + 1

        return 0

    async def _async_write_plan(self, plan: SourcePlan, written: WrittenDays, /) -> None:
        """Write the statistics of the last days of a source, ``written`` gets their hourly energy.

        A day without loaded quarter-hour values keeps its statistics rows, without rows it is left out.
        """
        for series in plan.source.series:
            written[series.statistic_id] = {
                day: hourly
                for day in plan.days
                if (
                    hourly := self._day_statistics(
                        day,
                        series,
                        loaded=plan.loaded.get(day),
                        existing=plan.existing[series.statistic_id].get(day),
                    )
                )
            }
            await self._async_write_series(
                series,
                dt_util.start_of_local_day(plan.days[0]),
                list(written[series.statistic_id].values()),
            )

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
        while days and any(
            daily[profile_type].get(days[-1], (0.0, ProfileValueStatus.MISSING.value))[1]
            == ProfileValueStatus.MISSING.value
            for profile_type in profile_types
        ):
            days = days[:-1]

        return days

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

        # A day with a single row at midnight has the daily value of an earlier version.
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

    async def _async_write_supplier(
        self, plan: SourcePlan, supplier: SupplierStatistic, written: WrittenDays, /
    ) -> None:
        """Write the energy of the supplier on the last days of the meter point.

        A day whose meter point or share of an energy community with values on that day is not written keeps the
        statistics rows of the supplier, without rows it is left out.
        """
        days: dict[date, HourlyValues] = {}

        for day in plan.days:
            values: list[HourlyValues | None] = [
                written.get(statistic_id, {}).get(day) for statistic_id in supplier.statistic_ids(day)
            ]
            complete: list[HourlyValues] = [hourly for hourly in values if hourly is not None]

            if len(complete) == len(values):
                days[day] = self._supplier_day(complete[0], complete[1:])
            elif day in plan.existing[supplier.statistic_id]:
                days[day] = plan.existing[supplier.statistic_id][day]

        await self._async_write_series(supplier, dt_util.start_of_local_day(plan.days[0]), list(days.values()))

    async def _async_day_statistics(self, statistic_id: str, day: date, /) -> HourlyValues:
        """Return the hourly energy of the statistics rows of a day."""
        return (
            await self._async_hourly_statistics(
                statistic_id,
                dt_util.start_of_local_day(day),
                dt_util.start_of_local_day(day + timedelta(days=1)),
            )
        ).get(day, [])

    @staticmethod
    def _supplier_day(total: HourlyValues, shares: list[HourlyValues], /) -> HourlyValues:
        """Return the hourly energy of the meter point minus the shares."""
        hourly: dict[datetime, float] = dict(total)

        for share in shares:
            for hour, value in share:
                hourly[hour] = hourly.get(hour, 0.0) - value

        return list(hourly.items())

    async def _async_write_older_days(self, plans: list[SourcePlan], written: WrittenDays, /) -> None:
        """Write the loaded days before the first day of every statistic.

        The days end before the newest day that is not loaded or has no quarter-hour values of the portal, the history
        of the statistic ends at a day without them. The new days start with the sum 0, the sums of the later rows are
        raised by their energy. The writes come after all reads, so no read sees a raise that is not done yet.
        """
        older: WrittenDays = {}
        # Days of every statistic that are loaded in a later update.
        unloaded: dict[str, set[date]] = {}

        for plan in plans:
            for series in plan.source.series:
                older[series.statistic_id] = self._older_days(series, plan.loaded)
                # The days before a history that ended in this update are never loaded.
                unloaded[series.statistic_id] = {
                    day for day in plan.needed - plan.loaded.keys() if day >= self._histories[series.statistic_id].start
                }

        for plan in plans:
            if plan.source.supplier is not None:
                older[plan.source.supplier.statistic_id] = await self._async_supplier_older_days(
                    plan.source.supplier,
                    plan.source.days.date_from,
                    older,
                    unloaded,
                    written,
                )

        for plan in plans:
            for statistic in plan.source.statistics:
                await self._async_prepend(statistic, older[statistic.statistic_id])

    def _older_days(
        self, series: StatisticSeries, loaded: dict[date, list[dict[str, Any]]], /
    ) -> dict[date, HourlyValues]:
        """Return the hourly energy of the loaded days before the first day of a statistic, the newest days first."""
        history: StatisticHistory = self._histories[series.statistic_id]
        days: dict[date, HourlyValues] = {}
        day: date = history.first_day - timedelta(days=1)

        while day in loaded:
            # The portal has no quarter-hour values before a day without them, e.g. before a smart meter.
            if not series.has_values(loaded[day]):
                history.start = day + timedelta(days=1)
                break

            days[day] = self._hourly_values(day, series, loaded[day])
            day -= timedelta(days=1)

        return days

    async def _async_supplier_older_days(
        self,
        supplier: SupplierStatistic,
        date_from: date,
        older: WrittenDays,
        unloaded: dict[str, set[date]],
        written: WrittenDays,
        /,
    ) -> dict[date, HourlyValues]:
        """Return the hourly energy of the supplier on up to `MAX_STATISTICS_REQUESTS` days before its first day.

        The days end after the last day whose values of the meter point or of a share are not loaded yet, also the
        last days of a share that ended before them, e.g. of a revoked energy community. A share whose history ended
        has no energy before its first day. The values come from the new days, the last days written in this update
        or the statistics rows.
        """
        history: StatisticHistory = self._histories[supplier.statistic_id]
        # The supplier keeps up with the older days of its meter point, which grow by at most one day per request.
        lower: date = max(date_from, history.first_day - timedelta(days=MAX_STATISTICS_REQUESTS))
        days: dict[date, HourlyValues] = {}
        day: date = history.first_day - timedelta(days=1)

        # The days of a statistic before its first day are loaded later.
        while day >= lower and not any(
            day in unloaded.get(statistic_id, set()) or self._is_pending(statistic_id, day, older, total=index == 0)
            for index, statistic_id in enumerate(supplier.statistic_ids(day))
        ):
            values: list[HourlyValues] = [
                await self._async_older_hourly(statistic_id, day, older, written)
                for statistic_id in supplier.statistic_ids(day)
            ]
            days[day] = self._supplier_day(values[0], values[1:])
            day -= timedelta(days=1)

        return days

    def _is_pending(self, statistic_id: str, day: date, older: WrittenDays, /, *, total: bool) -> bool:
        """Return whether the day of a statistic is not loaded yet, or for the meter point will never be."""
        history: StatisticHistory | None = self._histories.get(statistic_id)

        if history is None:
            return True

        first_day: date = min(older.get(statistic_id, {}), default=history.first_day)
        return day < first_day and (total or first_day > history.start)

    async def _async_older_hourly(
        self, statistic_id: str, day: date, older: WrittenDays, written: WrittenDays, /
    ) -> HourlyValues:
        """Return the hourly energy of a statistic on a day of the new days, the written days or its statistics rows.

        The rows written in this update are not in the recorder yet, e.g. the last days of a share that ended.
        """
        for days in (older, written):
            if day in days.get(statistic_id, {}):
                return days[statistic_id][day]

        return await self._async_day_statistics(statistic_id, day)

    async def _async_prepend(self, statistic: Statistic, days: dict[date, HourlyValues], /) -> None:
        """Write the hourly energy of days before the first day of a statistic and raise the sums of the later rows."""
        history: StatisticHistory = self._histories[statistic.statistic_id]

        if not days:
            return

        await self._async_write_series(
            statistic,
            dt_util.start_of_local_day(min(days)),
            [hourly for _day, hourly in sorted(days.items())],
            base=0.0,
        )
        get_instance(self.hass).async_adjust_statistics(
            statistic.statistic_id,
            dt_util.start_of_local_day(history.first_day),
            sum(value for hourly in days.values() for _hour, value in hourly),
            UnitOfEnergy.KILO_WATT_HOUR,
        )
        history.first_day = min(days)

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
        if not days:
            return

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
    ) -> HourlyValues | None:
        """Return the hourly energy of a day from its quarter-hour values or its statistics, or `None` without both."""
        if loaded is not None and series.has_values(loaded):
            return cls._hourly_values(day, series, loaded)

        return existing

    @staticmethod
    def _hourly_values(day: date, series: StatisticSeries, items: list[dict[str, Any]], /) -> HourlyValues:
        """Return the energy of a statistic in every hour of the local day, also of hours without values."""
        hour: datetime = dt_util.as_utc(dt_util.start_of_local_day(day))
        end: datetime = dt_util.as_utc(dt_util.start_of_local_day(day + timedelta(days=1)))
        sums: dict[datetime, float] = {}

        while hour < end:
            sums[hour] = 0.0
            hour += timedelta(hours=1)

        for item in items:
            # Other profile types of the items do not count.
            sign: int = series.signs.get(item["type"], 0)

            for value in item.get("profileValues", []):
                # The values start at full quarter-hours in UTC, the start of their hour is the same in local time.
                start: datetime = dt_util.as_utc(datetime.fromisoformat(value["datetime"])).replace(minute=0)

                if start in sums:
                    sums[start] += sign * value["value"]

        return list(sums.items())
