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


@dataclass(frozen=True, kw_only=True)
class StatisticsSource:
    """Profile of a meter point or an energy community with the statistics calculated from it."""

    # Days with profile data.
    days: DateRange
    fetch: ProfileFetcher
    series: tuple[StatisticSeries, ...]
    # Day whose quarter-hour values are already loaded, e.g. by a request for the sensors.
    loaded_day: LoadedDay | None = None

    @classmethod
    def for_meter_point(
        cls,
        meter_point: MeterPoint,
        days: DateRange,
        /,
        *,
        fetch: ProfileFetcher,
        loaded_day: LoadedDay,
    ) -> StatisticsSource:
        """Return the source of the L1 statistic of a meter point, e.g. `netzooe_eservice:at00…1_import`."""
        synth_profile: str = meter_point.pod["synthProfile"]
        direction: str = STATISTICS_DIRECTIONS[METER_POINT_DEVICE_TYPES[synth_profile]]

        return cls(
            days=days,
            fetch=fetch,
            series=(
                StatisticSeries(
                    statistic_id=f"{DOMAIN}:{slugify(meter_point.mpan)}_{direction}",
                    translation_key=f"statistic_{direction}",
                    device_name=f"{synth_profile} ({short_device_id(meter_point.mpan)})",
                    added=ProfileType.ACTIVE_CURRENT,
                ),
            ),
            loaded_day=loaded_day,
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
        """Return the source of the energy community and the supplier statistic of an energy community device.

        The IDs start with the key of the device, e.g. `netzooe_eservice:at00…1_cc100001_supplier_import`.
        """
        meter_point: MeterPoint = timeslices[0].meter_point
        synth_profile: str = meter_point.pod["synthProfile"]
        direction: str = STATISTICS_DIRECTIONS[METER_POINT_DEVICE_TYPES[synth_profile]]
        # The same name as the device of the energy community.
        device_name: str = (
            f"{synth_profile}: {timeslices[0].data['energyCommunityName']} ({short_device_id(meter_point.mpan)})"
        )

        return cls(
            days=DateRange(
                min(timeslice.available.date_from for timeslice in timeslices),
                max(timeslice.available.date_to for timeslice in timeslices),
            ),
            fetch=fetch,
            series=tuple(
                StatisticSeries(
                    statistic_id=f"{DOMAIN}:{slugify(device_key)}_{kind}_{direction}",
                    translation_key=f"statistic_{kind}_{direction}",
                    device_name=device_name,
                    added=added,
                    subtracted=subtracted,
                )
                for kind, (added, subtracted) in ENERGY_COMMUNITY_PROFILE_TYPES[direction].items()
            ),
        )


class EnergyStatistics:
    """Imports the hourly energy of the profiles as external statistics for the energy dashboard."""

    def __init__(self, hass: HomeAssistant, /) -> None:
        """Initialize the statistics."""
        self.hass: HomeAssistant = hass

    async def async_import(self, sources: list[StatisticsSource], /) -> None:
        """Import the energy of the last days of all sources, the requests of single days are shared in this order."""
        remaining_requests: int = MAX_STATISTICS_REQUESTS

        for source in sources:
            remaining_requests -= await self._async_import_source(source, max_requests=remaining_requests)

    async def _async_import_source(self, source: StatisticsSource, /, *, max_requests: int) -> int:
        """Rewrite the statistics of the last days of a source and return the number of day requests.

        Every day gets the hourly sums of its quarter-hour values, or its daily value at midnight until they are
        loaded. Days without hourly statistics or whose daily value changed are loaded, the oldest first. The last
        days are left out while a value of the portal is missing or not complete.
        """
        # The portal has no values for today.
        last_day: date = min(source.days.date_to, dt_util.now().date() - timedelta(days=1))
        first_day: date = max(source.days.date_from, last_day - timedelta(days=STATISTICS_DAYS - 1))

        if first_day > last_day:
            return 0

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
            return 0

        start: datetime = dt_util.start_of_local_day(days[0])
        end: datetime = dt_util.start_of_local_day(days[-1] + timedelta(days=1))
        existing: dict[str, dict[date, HourlyValues]] = {
            series.statistic_id: await self._async_hourly_statistics(series.statistic_id, start, end)
            for series in source.series
        }
        loaded: dict[date, list[dict[str, Any]]] = dict([source.loaded_day]) if source.loaded_day else {}
        requested_days: list[date] = [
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
        ][:max_requests]
        loaded |= dict(
            zip(
                requested_days,
                await async_gather_limited(
                    partial(source.fetch, DateRange(day, day), granularity=Granularity.QUARTER_OF_AN_HOUR)
                    for day in requested_days
                ),
                strict=True,
            ),
        )

        for series in source.series:
            await self._async_write_series(
                series,
                start,
                [
                    self._day_statistics(
                        day,
                        series,
                        loaded=loaded.get(day),
                        existing=existing[series.statistic_id].get(day),
                        daily_value=self._series_daily_value(series, daily, day),
                    )
                    for day in days
                ],
            )

        return len(requested_days)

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

    async def _async_write_series(self, series: StatisticSeries, start: datetime, days: list[HourlyValues], /) -> None:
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

    async def _async_statistic_name(self, series: StatisticSeries, /) -> str:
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
    def _statistic_metadata(series: StatisticSeries, /, *, name: str) -> StatisticMetaData:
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

        for item in items:
            if item["type"] not in series.profile_types:
                continue

            sign: int = 1 if item["type"] == series.added.value else -1

            for value in item.get("profileValues", []):
                # The values start at full quarter-hours in UTC, the start of their hour is the same in local time.
                start: datetime = dt_util.as_utc(datetime.fromisoformat(value["datetime"])).replace(minute=0)

                if start in sums:
                    sums[start] += sign * value["value"]

        return list(sums.items())
