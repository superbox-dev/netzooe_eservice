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
from .const import MAX_STATISTICS_REQUESTS
from .const import METER_POINT_DEVICE_TYPES
from .const import STATISTICS_DAYS
from .const import STATISTICS_DIRECTIONS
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


class EnergyStatistics:
    """Imports the hourly energy of the profiles as external statistics for the energy dashboard."""

    def __init__(self, hass: HomeAssistant, /) -> None:
        """Initialize the statistics."""
        self.hass: HomeAssistant = hass

    async def async_import(self, sources: list[StatisticsSource], /) -> None:
        """Rewrite the statistics of the last days of all sources, then those of the suppliers.

        Every day gets the hourly sums of its quarter-hour values, or its daily value at midnight until they are
        loaded. The statistics of the suppliers are calculated from the written days.
        """
        plans: list[SourcePlan] = [plan for source in sources if (plan := await self._async_plan(source)) is not None]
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
            [first_day + timedelta(days=offset) for offset in range((last_day - first_day).days + 1)],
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

    @staticmethod
    def _requests(plans: list[SourcePlan], /) -> list[tuple[SourcePlan, date]]:
        """Return the days whose quarter-hour values are loaded in this update.

        The newest days come first, each day of all sources of a meter point together, so its supplier statistic gets
        hourly values with them.
        """
        groups: dict[str, list[SourcePlan]] = defaultdict(list)

        for plan in plans:
            groups[plan.source.group].append(plan)

        requests: list[tuple[SourcePlan, date]] = [
            (plan, day)
            for day in sorted({day for plan in plans for day in plan.needed}, reverse=True)
            for group in groups.values()
            for plan in group
            if day in plan.needed
        ]
        return requests[:MAX_STATISTICS_REQUESTS]

    async def _async_write_plan(self, plan: SourcePlan, written: WrittenDays, /) -> None:
        """Write the statistics of the days of a source, ``written`` gets their hourly energy."""
        start: datetime = dt_util.start_of_local_day(plan.days[0])

        for series in plan.source.series:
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
        rows: dict[str, list[StatisticsRow]] = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            start,
            end,
            {statistic_id},
            "hour",
            None,
            {"change"},
        )
        hourly: dict[date, HourlyValues] = defaultdict(list)

        for row in rows.get(statistic_id, []):
            hour: datetime = dt_util.utc_from_timestamp(row["start"])
            hourly[dt_util.as_local(hour).date()].append((hour, row.get("change") or 0.0))

        return hourly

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
        """
        days: dict[date, HourlyValues] = {}

        for day, total in sorted(written.get(supplier.total, {}).items()):
            shares: list[HourlyValues | None] = [
                written.get(share.statistic_id, {}).get(day)
                for share in supplier.shares
                if share.days.date_from <= day <= share.days.date_to
            ]
            complete_shares: list[HourlyValues] = [share for share in shares if share is not None]

            if len(complete_shares) < len(shares):
                break

            days[day] = self._supplier_day(day, total, complete_shares)

        if days:
            await self._async_write_series(supplier, dt_util.start_of_local_day(min(days)), list(days.values()))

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
                dt_util.as_utc(dt_util.start_of_local_day(day)),
                sum(value for _hour, value in total) - sum(value for share in shares for _hour, value in share),
            ),
        ]

    async def _async_write_series(self, series: Statistic, start: datetime, days: list[HourlyValues], /) -> None:
        """Write the hourly energy of the days of a statistic, continuing the sum of the last row before the start."""
        total: float = await self._async_sum_before(series.statistic_id, start)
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
        rows: dict[str, list[StatisticsRow]] = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            start - timedelta(days=STATISTICS_DAYS),
            start,
            {statistic_id},
            "hour",
            None,
            {"sum"},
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
            return cls._hourly_values(day, series, loaded)

        if existing is not None and (len(existing) > 1 or daily_value is None):
            return existing

        return [(dt_util.as_utc(dt_util.start_of_local_day(day)), daily_value)] if daily_value is not None else []

    @staticmethod
    def _hourly_values(day: date, series: StatisticSeries, items: list[dict[str, Any]], /) -> HourlyValues:
        """Return the energy of a statistic in every hour of the local day, also of hours without values."""
        hour: datetime = dt_util.as_utc(dt_util.start_of_local_day(day))
        end: datetime = dt_util.as_utc(dt_util.start_of_local_day(day + timedelta(days=1)))
        sums: dict[datetime, float] = {}

        while hour < end:
            sums[hour] = 0.0
            hour += timedelta(hours=1)

        # Other profile types of the items do not count.
        signs: dict[str, int] = {series.added.value: 1} | (
            {series.subtracted.value: -1} if series.subtracted is not None else {}
        )

        for item in items:
            sign: int = signs.get(item["type"], 0)

            for value in item.get("profileValues", []):
                # The values start at full quarter-hours in UTC, the start of their hour is the same in local time.
                start: datetime = dt_util.as_utc(datetime.fromisoformat(value["datetime"])).replace(minute=0)

                if start in sums:
                    sums[start] += sign * value["value"]

        return list(sums.items())
