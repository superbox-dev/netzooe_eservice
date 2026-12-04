# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Statistics of the hourly energy of the meter points for the energy dashboard."""

from __future__ import annotations

from collections import defaultdict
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
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify
from homeassistant.util.unit_conversion import EnergyConverter
from netzooe_eservice_api.constants import Granularity

from .const import DOMAIN
from .const import MAX_STATISTICS_REQUESTS
from .const import METER_POINT_DEVICE_TYPES
from .const import STATISTICS_DAYS
from .const import STATISTICS_DIRECTIONS
from .const import STATISTICS_TOLERANCE
from .util import async_gather_limited
from .util import short_device_id

if TYPE_CHECKING:
    from homeassistant.components.recorder.statistics import StatisticsRow
    from homeassistant.core import HomeAssistant

    from .coordinator import DateRange
    from .coordinator import MeterPoint

# Start of every hour of a day with its energy in kWh.
type HourlyValues = list[tuple[datetime, float]]
# Last day with profile data of a meter point with its quarter-hour values.
type LastDay = tuple[date, list[dict[str, Any]]]


class ProfileValuesFetcher(Protocol):
    """Fetches the single values of the L1 profile of a meter point from the portal."""

    async def __call__(
        self,
        meter_point: MeterPoint,
        date_from: date,
        date_to: date,
        /,
        *,
        granularity: Granularity,
    ) -> list[dict[str, Any]]:
        """Return the single values of the L1 profile of the days in the given resolution."""


class EnergyStatistics:
    """Imports the hourly energy of the meter points as external statistics for the energy dashboard."""

    def __init__(self, hass: HomeAssistant, /, *, fetch_values: ProfileValuesFetcher) -> None:
        """Initialize the statistics with the function that fetches the profile values."""
        self.hass: HomeAssistant = hass
        self._fetch_values: ProfileValuesFetcher = fetch_values

    async def async_import(self, meter_points: list[MeterPoint], /, *, last_days: dict[str, LastDay]) -> None:
        """Import the energy of the last days of all meter points.

        ``last_days`` has the quarter-hour values of the last day with profile data of each meter point.
        """
        remaining_requests: int = MAX_STATISTICS_REQUESTS

        for meter_point in meter_points:
            remaining_requests -= await self._async_import_meter_point(
                meter_point,
                last_day=last_days.get(meter_point.mpan),
                max_requests=remaining_requests,
            )

    async def _async_import_meter_point(
        self,
        meter_point: MeterPoint,
        /,
        *,
        last_day: LastDay | None,
        max_requests: int,
    ) -> int:
        """Rewrite the statistics of the last days of a meter point and return the number of day requests.

        Every day gets the hourly sums of its quarter-hour values, or its daily value at midnight until they are
        loaded. Days without hourly statistics or whose daily value changed are loaded, the oldest first.
        """
        available: DateRange | None = meter_point.available

        if available is None:
            return 0

        first_day: date = max(available.date_from, available.date_to - timedelta(days=STATISTICS_DAYS - 1))
        days: list[date] = [
            first_day + timedelta(days=offset) for offset in range((available.date_to - first_day).days + 1)
        ]
        statistic_id: str = self._statistic_id(meter_point)
        start: datetime = dt_util.start_of_local_day(first_day)

        existing: dict[date, HourlyValues] = await self._async_hourly_statistics(
            statistic_id,
            start,
            dt_util.start_of_local_day(available.date_to + timedelta(days=1)),
        )
        total: float = await self._async_sum_before(statistic_id, start)
        daily_values: dict[date, float] = self._daily_values(
            await self._fetch_values(meter_point, first_day, available.date_to, granularity=Granularity.DAY),
        )

        loaded: dict[date, list[dict[str, Any]]] = dict([last_day]) if last_day else {}
        requested_days: list[date] = [
            day
            for day in days
            if day not in loaded and self._needs_quarter_hours(existing.get(day), daily_values.get(day))
        ][:max_requests]
        loaded |= dict(
            zip(
                requested_days,
                await async_gather_limited(
                    partial(self._fetch_values, meter_point, day, day, granularity=Granularity.QUARTER_OF_AN_HOUR)
                    for day in requested_days
                ),
                strict=True,
            ),
        )

        statistics: list[StatisticData] = []

        for day in days:
            for hour, value in self._day_statistics(
                day,
                loaded=loaded.get(day),
                existing=existing.get(day),
                daily_value=daily_values.get(day),
            ):
                total += value
                statistics.append(StatisticData(start=hour, sum=total))

        async_add_external_statistics(self.hass, self._statistic_metadata(meter_point, statistic_id), statistics)

        return len(requested_days)

    @staticmethod
    def _statistic_id(meter_point: MeterPoint, /) -> str:
        """Return the ID of the statistics of a meter point, e.g. `netzooe_eservice:at00…1_import`."""
        direction: str = STATISTICS_DIRECTIONS[METER_POINT_DEVICE_TYPES[meter_point.pod["synthProfile"]]]
        return f"{DOMAIN}:{slugify(meter_point.mpan)}_{direction}"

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
    def _daily_values(values: list[dict[str, Any]], /) -> dict[date, float]:
        """Return the daily values of the portal by their local day."""
        return {dt_util.as_local(datetime.fromisoformat(value["datetime"])).date(): value["value"] for value in values}

    @staticmethod
    def _needs_quarter_hours(existing: HourlyValues | None, daily_value: float | None, /) -> bool:
        """Return whether a day has no hourly statistics or its daily value differs from them."""
        # A day with only its daily value has a single row at midnight.
        if existing is None or len(existing) <= 1:
            return True

        return daily_value is not None and abs(sum(value for _hour, value in existing) - daily_value) > (
            STATISTICS_TOLERANCE
        )

    @classmethod
    def _day_statistics(
        cls,
        day: date,
        /,
        *,
        loaded: list[dict[str, Any]] | None,
        existing: HourlyValues | None,
        daily_value: float | None,
    ) -> HourlyValues:
        """Return the hourly energy of a day from its quarter-hour values, its statistics or its daily value."""
        if loaded is not None:
            return cls._hourly_values(day, loaded)

        if existing is not None and (len(existing) > 1 or daily_value is None):
            return existing

        return [(dt_util.as_utc(dt_util.start_of_local_day(day)), daily_value)] if daily_value is not None else []

    @staticmethod
    def _hourly_values(day: date, values: list[dict[str, Any]], /) -> HourlyValues:
        """Return the sums of the quarter-hour values of every hour of the local day, also of hours without values."""
        hour: datetime = dt_util.as_utc(dt_util.start_of_local_day(day))
        end: datetime = dt_util.as_utc(dt_util.start_of_local_day(day + timedelta(days=1)))
        sums: dict[datetime, float] = {}

        while hour < end:
            sums[hour] = 0.0
            hour += timedelta(hours=1)

        for value in values:
            # The values start at full quarter-hours in UTC, the start of their hour is the same in local time.
            start: datetime = dt_util.as_utc(datetime.fromisoformat(value["datetime"])).replace(minute=0)

            if start in sums:
                sums[start] += value["value"]

        return list(sums.items())

    @staticmethod
    def _statistic_metadata(meter_point: MeterPoint, statistic_id: str, /) -> StatisticMetaData:
        """Return the metadata of the statistics of a meter point."""
        direction: str = statistic_id.rsplit("_", 1)[1]

        return StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=f"{meter_point.pod['synthProfile']} ({short_device_id(meter_point.mpan)}) {direction}",
            source=DOMAIN,
            statistic_id=statistic_id,
            unit_class=EnergyConverter.UNIT_CLASS,
            unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        )
