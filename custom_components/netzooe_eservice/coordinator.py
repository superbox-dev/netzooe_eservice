# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""DataUpdateCoordinator for the Netz OÖ eService integration."""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from datetime import datetime
from datetime import timedelta
from functools import partial
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.translation import async_get_translations
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util import dt as dt_util
from netzooe_eservice_api.api import ConsumptionsProfilePod
from netzooe_eservice_api.api import NetzOOEeServiceAPI
from netzooe_eservice_api.constants import Branch
from netzooe_eservice_api.constants import ConsentStatus
from netzooe_eservice_api.constants import Granularity
from netzooe_eservice_api.constants import ProfileType
from netzooe_eservice_api.constants import TrendType
from netzooe_eservice_api.error import APIError
from netzooe_eservice_api.error import AuthenticationError

from .const import CONF_FREQUENT_UPDATES
from .const import CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA
from .const import CONF_SHOW_INACTIVE_METER_POINTS
from .const import CONF_SHOW_REVOKED_ENERGY_COMMUNITIES
from .const import CONF_STATISTICS_COMPLETE_DAYS_ONLY
from .const import DEFAULT_FREQUENT_UPDATES
from .const import DEFAULT_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA
from .const import DEFAULT_SHOW_INACTIVE_METER_POINTS
from .const import DEFAULT_SHOW_REVOKED_ENERGY_COMMUNITIES
from .const import DEFAULT_STATISTICS_COMPLETE_DAYS_ONLY
from .const import DOMAIN
from .const import ENERGY_COMMUNITY_DEVICE_TYPES
from .const import ENERGY_COMMUNITY_ID_SERVICE_PROVIDER
from .const import METER_READING_REFERENCE_NUMBERS
from .const import PEAK_POWER_REFERENCE_NUMBERS
from .const import PROFILE_DATA_DELAY
from .const import SCAN_INTERVAL
from .const import SCAN_INTERVAL_FULL
from .const import DeviceType
from .statistics import EnergyStatistics
from .statistics import StatisticsSource
from .util import DateRange
from .util import async_gather_limited

if TYPE_CHECKING:
    from aiohttp import ClientSession
    from homeassistant.core import HomeAssistant

    from .statistics import LoadedDay


_LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

type NetzOOEeServiceConfigEntry = ConfigEntry[NetzOOEeServiceDataUpdateCoordinator]
type ConsentsMap = dict[str, list[dict[str, Any]]]
# Profile type, target list, time range and list for the single values of an L1 profile request of a meter point.
type ProfileRequestSpec = tuple[ProfileType, list[dict[str, Any]], DateRange, list[dict[str, Any]] | None]


@dataclass(frozen=True, kw_only=True)
class ProfilePeriods:
    """Date ranges of the consumption profiles that are requested in a full update."""

    # Last day with L1/L2 profile data of the energy communities.
    cutoff: date
    # All days of the previous month.
    last_month: DateRange

    @classmethod
    def from_today(cls, today: date, /) -> ProfilePeriods:
        """Return the date ranges for the given day."""
        last_day_of_last_month: date = today.replace(day=1) - timedelta(days=1)

        return cls(
            cutoff=today - PROFILE_DATA_DELAY,
            last_month=DateRange(last_day_of_last_month.replace(day=1), last_day_of_last_month),
        )


@dataclass(frozen=True, kw_only=True)
class MeterPoint:
    """Point of delivery with the contract whose contract account requests its consumption profiles."""

    pod: dict[str, Any]
    contract: dict[str, Any]
    device_type: str
    # Name of the portal (`displayName`), or the translated name of the device type without one.
    name: str
    # Days of the meter point that are used, limited to the contract without the data of inactive contract accounts.
    usable: DateRange

    @property
    def contract_account_number(self) -> str:
        """Return the contract account number of the contract."""
        number: str = self.contract["contractAccount"]["contractAccountNumber"]
        return number

    @property
    def mpan(self) -> str:
        """Return the meter point administration number."""
        mpan: str = self.pod["meterPointAdministrationNumber"]
        return mpan

    @property
    def available(self) -> DateRange | None:
        """Return the used days with profile data, or `None` without profile data."""
        profile_days: DateRange | None = self.profile_days
        return profile_days.intersection(self.usable) if profile_days else None

    @property
    def profile_days(self) -> DateRange | None:
        """Return all days with profile data, also from before the current contract, or `None` without them."""
        time_range: dict[str, str] | None = self.pod.get("availableTimeRange")

        if not time_range:
            return None

        return DateRange(date.fromisoformat(time_range["from"]), date.fromisoformat(time_range["to"]))

    @property
    def has_reactive_energy(self) -> bool:
        """Return whether the portal has the reactive energy, it is in `profiles`, not in `availableProfileTypes`."""
        return any(
            profile["profileType"] == ProfileType.REACTIVE_CURRENT.value for profile in self.pod.get("profiles") or []
        )


@dataclass(frozen=True, kw_only=True)
class Timeslice:
    """Energy community timeslice of a meter point."""

    meter_point: MeterPoint
    data: dict[str, Any]
    # Days of the timeslice with profile data that are used.
    available: DateRange


@dataclass(frozen=True, kw_only=True)
class ProfileRequest:
    """Consumption profile request of a time range."""

    # Lists of the device data the profile is appended to.
    targets: tuple[list[dict[str, Any]], ...]
    date_range: DateRange


@dataclass(frozen=True, kw_only=True)
class EnergyCommunityProfileRequest(ProfileRequest):
    """Consumption profile request of an energy community timeslice."""

    timeslice: Timeslice


@dataclass(frozen=True, kw_only=True)
class MeterPointProfileRequest(ProfileRequest):
    """L1 consumption profile request of a meter point."""

    meter_point: MeterPoint
    profile_type: ProfileType
    # List the profile items with their single values are appended to, only for the statistics.
    profile_items: list[dict[str, Any]] | None = None


class NetzOOEeServiceDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator to fetch the data of all meter points and energy communities from the eService portal."""

    config_entry: NetzOOEeServiceConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: NetzOOEeServiceConfigEntry,
        /,
        *,
        username: str,
        password: str,
        session: ClientSession,
    ) -> None:
        """Initialize the coordinator."""
        self.api: NetzOOEeServiceAPI = NetzOOEeServiceAPI(
            username=username,
            password=password,
            session=session,
        )

        # Details of all electricity meter points of the last full update, also of skipped ones, for the diagnostics.
        self.pods: list[dict[str, Any]] = []
        self._last_full_update: datetime | None = None
        self._statistics: EnergyStatistics = EnergyStatistics(
            hass,
            complete_days_only=entry.options.get(
                CONF_STATISTICS_COMPLETE_DAYS_ONLY,
                DEFAULT_STATISTICS_COMPLETE_DAYS_ONLY,
            ),
        )
        self._logged_warnings: set[str] = set()

        self.frequent_updates: bool = entry.options.get(CONF_FREQUENT_UPDATES, DEFAULT_FREQUENT_UPDATES)
        self.show_revoked_energy_communities: bool = entry.options.get(
            CONF_SHOW_REVOKED_ENERGY_COMMUNITIES,
            DEFAULT_SHOW_REVOKED_ENERGY_COMMUNITIES,
        )
        self.include_inactive_contract_account_data: bool = entry.options.get(
            CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA,
            DEFAULT_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA,
        )
        self.show_inactive_meter_points: bool = entry.options.get(
            CONF_SHOW_INACTIVE_METER_POINTS,
            DEFAULT_SHOW_INACTIVE_METER_POINTS,
        )

        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL if self.frequent_updates else SCAN_INTERVAL_FULL,
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch all data, or with frequent updates only the energy community data in between full updates."""
        now: datetime = dt_util.now()
        # Compare in UTC, the difference of two local times ignores a DST change in between.
        now_utc: datetime = dt_util.as_utc(now)

        # Without frequent updates the coordinator only runs every SCAN_INTERVAL_FULL,
        # so always do a full update (avoids missing it because of scheduling jitter).
        full_update: bool = (
            not self.frequent_updates
            or self._last_full_update is None
            or now_utc - self._last_full_update >= SCAN_INTERVAL_FULL
        )

        try:
            if full_update:
                data: dict[str, Any] = await self._async_fetch_all_data(ProfilePeriods.from_today(now.date()))
                self._last_full_update = now_utc
            else:
                data = await self._async_fetch_energy_community_data()
        except AuthenticationError as error:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="authentication_error",
            ) from error
        except APIError as error:
            if self.data is None:
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="update_failed",
                    translation_placeholders={"error": str(error)},
                ) from error

            self._warn_once("api_error", "Update failed, using cached data: %s", error)
            return self.data

        if self._warning_resolved("api_error"):
            _LOGGER.info("The eService portal is available again")

        return data

    async def _async_fetch_all_data(self, periods: ProfilePeriods, /) -> dict[str, Any]:
        """Fetch the data of all meter points and their energy communities."""
        consents_map: ConsentsMap = await self._async_fetch_consents_map()
        self.pods = await self._async_fetch_pods()
        translations: dict[str, str] = await async_get_translations(
            self.hass,
            self.hass.config.language,
            "common",
            {DOMAIN},
        )

        data: dict[str, Any] = {}
        energy_community_requests: list[EnergyCommunityProfileRequest] = []
        meter_point_requests: list[MeterPointProfileRequest] = []
        meter_points: list[MeterPoint] = []
        # Timeslices with profile data of every energy community, also of hidden ones, for the statistics.
        energy_community_timeslices: dict[str, list[Timeslice]] = {}

        for pod in self.pods:
            meter_point: MeterPoint | None = self._get_meter_point(pod, translations=translations)

            if meter_point is None:
                continue

            meter_points.append(meter_point)

            meter_point_requests += self._append_meter_point_data(data, meter_point, periods=periods)
            energy_community_requests += self._append_energy_communities(
                data,
                meter_point,
                consents_map=consents_map,
                periods=periods,
                timeslices=energy_community_timeslices,
            )

        # Request the profiles of the energy communities and meter points together, within the same limit.
        profiles: list[list[dict[str, Any]]] = await async_gather_limited(
            [
                *(
                    partial(self._async_fetch_energy_community_profile, request)
                    for request in energy_community_requests
                ),
                *(partial(self._async_fetch_meter_point_profile, request) for request in meter_point_requests),
            ],
        )
        requests: list[ProfileRequest] = [*energy_community_requests, *meter_point_requests]

        for request, profile in zip(requests, profiles, strict=True):
            for target in request.targets:
                target.extend(profile)

        await self._async_import_statistics(
            self._statistics_sources(meter_points, meter_point_requests, energy_community_timeslices),
        )

        return data

    def _statistics_sources(
        self,
        meter_points: list[MeterPoint],
        meter_point_requests: list[MeterPointProfileRequest],
        energy_community_timeslices: dict[str, list[Timeslice]],
        /,
    ) -> list[StatisticsSource]:
        """Return the statistics sources, the meter points first, they share the requests of single days.

        The statistics cover all days with profile data and all energy communities, independent of the options.
        """
        energy_communities: dict[str, list[StatisticsSource]] = {}

        for device_key, timeslices in energy_community_timeslices.items():
            energy_communities.setdefault(timeslices[0].meter_point.mpan, []).append(
                StatisticsSource.for_energy_community(
                    device_key,
                    timeslices,
                    fetch=partial(self._async_fetch_energy_community_items, timeslices),
                ),
            )

        # Only the request of the last day with profile data keeps the profile items.
        loaded_days: dict[str, LoadedDay] = {
            request.meter_point.mpan: (request.date_range.date_from, request.profile_items)
            for request in meter_point_requests
            if request.profile_items is not None
        }
        sources: list[StatisticsSource] = []

        for meter_point in meter_points:
            profile_days: DateRange | None = meter_point.profile_days

            if profile_days is not None:
                sources.append(
                    StatisticsSource.for_meter_point(
                        meter_point,
                        profile_days,
                        fetch=partial(self._async_fetch_l1_profile, meter_point),
                        loaded_day=loaded_days.get(meter_point.mpan),
                        energy_communities=energy_communities.get(meter_point.mpan, []),
                    ),
                )

        return [*sources, *(source for sources_of_mpan in energy_communities.values() for source in sources_of_mpan)]

    async def _async_import_statistics(self, sources: list[StatisticsSource], /) -> None:
        """Import the statistics for the energy dashboard, a failed request of the portal keeps the sensor data."""
        try:
            await self._statistics.async_import(sources)
        except AuthenticationError:
            raise
        except APIError as error:
            self._warn_once("statistics_error", "Importing the statistics failed: %s", error)
            return

        if self._warning_resolved("statistics_error"):
            _LOGGER.info("Importing the statistics works again")

    async def _async_fetch_energy_community_items(
        self,
        timeslices: list[Timeslice],
        date_range: DateRange,
        /,
        *,
        granularity: Granularity,
    ) -> list[dict[str, Any]]:
        """Fetch the profile items of the timeslices of an energy community in the days and the given resolution."""
        items: list[dict[str, Any]] = []

        for timeslice in timeslices:
            timeslice_range: DateRange | None = timeslice.available.intersection(date_range)

            if timeslice_range is not None:
                items += await self._async_fetch_timeslice_profile(timeslice, timeslice_range, granularity=granularity)

        return items

    async def _async_fetch_consents_map(self) -> ConsentsMap:
        """Fetch the most recent consent per energy community, grouped by meter point."""
        latest_consents: dict[tuple[str, str], dict[str, Any]] = {}

        # The API returns the consent history, keep only the most recent consent.
        for consent in sorted(await self.api.consents(), key=self._valid_through, reverse=True):
            latest_consents.setdefault((consent["pod"], consent["serviceProvider"]), consent)

        consents_map: ConsentsMap = defaultdict(list)

        for consent in latest_consents.values():
            consents_map[consent["pod"]].append(consent)

        return consents_map

    @staticmethod
    def _valid_through(consent: dict[str, Any], /) -> tuple[date, date]:
        """Return the validity period of a consent."""
        return (
            date.fromisoformat(consent["validThrough"]["from"]),
            date.fromisoformat(consent["validThrough"]["to"]),
        )

    async def _async_fetch_pods(self) -> list[dict[str, Any]]:
        """Fetch the details of all electricity meter points."""
        dashboard: dict[str, Any] = await self.api.dashboard()

        return await async_gather_limited(
            partial(self.api.dashboard_pod_detail, pod["pod"])
            for pod in dashboard["podList"]
            if pod["branch"] == Branch.ELECTRICITY.value
        )

    def _get_meter_point(self, pod: dict[str, Any], /, *, translations: dict[str, str]) -> MeterPoint | None:
        """Return the meter point with its contract, or `None` if it is not shown.

        The portal only lists the current contract of a meter point, or the last one of an inactive meter point.
        Without the data of inactive contract accounts, only the days of this contract are used.
        The meter point has the name of the portal, or like in the portal the name of its type without one.
        """
        warning_key: str = f"inactive_meter_point_{pod['meterPointAdministrationNumber']}"

        if pod["active"]:
            self._warning_resolved(warning_key)
        elif not self.show_inactive_meter_points:
            # The meter point number is customer data, so it is not logged.
            self._warn_once(warning_key, "Skipping an inactive meter point")
            return None

        contract: dict[str, Any] = pod["contracts"][0]
        device_type: DeviceType = DeviceType.METER_POINT_EXPORT if pod["generation"] else DeviceType.METER_POINT_IMPORT

        return MeterPoint(
            pod=pod,
            contract=contract,
            device_type=device_type.value,
            name=pod.get("displayName") or translations[f"component.{DOMAIN}.common.{device_type.value.lower()}"],
            usable=(
                DateRange(date.min, date.max)
                if self.include_inactive_contract_account_data
                else DateRange(self._date(contract["moveinDate"]), self._date(contract["moveoutDate"]))
            ),
        )

    @staticmethod
    def _date(value: str, /) -> date:
        """Return the day of a date and time of the portal, e.g. `2026-06-17T00:00:00`."""
        return datetime.fromisoformat(value).date()

    def _warn_once(self, key: str, msg: str, /, *args: object) -> None:
        """Log a warning only once until its cause is gone (see `_warning_resolved`)."""
        if key not in self._logged_warnings:
            _LOGGER.warning(msg, *args)
            self._logged_warnings.add(key)

    def _warning_resolved(self, key: str, /) -> bool:
        """Mark the cause of a warning as gone and return whether the warning was logged."""
        if key not in self._logged_warnings:
            return False

        self._logged_warnings.discard(key)
        return True

    @classmethod
    def _append_meter_point_data(
        cls,
        data: dict[str, Any],
        meter_point: MeterPoint,
        /,
        *,
        periods: ProfilePeriods,
    ) -> list[MeterPointProfileRequest]:
        """Add the device data of a meter point and return the requests for its L1 profiles.

        - ``totalL1``: all profile data
        - ``monthlyL1``: profile data of the previous month
        - ``dailyL1``: profile data of the last day with data of the meter point
        """
        pod: dict[str, Any] = meter_point.pod
        meter_number: str = pod["actualMeter"]
        last_readings: list[dict[str, Any]] = meter_point.contract.get("lastReadingsResult", {}).get("values", [])
        # Some meter points have no billing periods or not every trend.
        trends: dict[str, dict[str, Any]] = {trend["type"]: trend for trend in pod.get("trends") or []}
        available_time_range: dict[str, str] | None = pod.get("availableTimeRange")

        def last_reading(reference_numbers: set[str]) -> dict[str, Any]:
            """Return the last reading of the meter for one of the reference numbers, or an empty dict."""
            return next(
                (
                    item
                    for item in last_readings
                    if item["meternumber"] == meter_number and item["referenceNumber"] in reference_numbers
                ),
                {},
            )

        device_data: dict[str, Any] = {
            "deviceName": meter_point.name,
            "deviceType": meter_point.device_type,
            "scaleType": pod["scaleType"],
            "snapStatus": pod.get("snapStatus"),
            "permittedPower": pod.get("permittedPower"),
            "lastBillingPeriod": cls._last_billing_period(pod.get("consumptions") or [], meter_point.usable),
            "monthlyPeakPower": cls._monthly_peak_power(meter_point, meter_number),
            "monthlyTrend": trends.get(TrendType.DAILY.value),
            "yearlyTrend": trends.get(TrendType.YEARLY.value),
            "supplier": pod["supplier"],
            "contractStart": cls._date(meter_point.contract["moveinDate"]).isoformat(),
            "meterNumber": meter_number,
            "profileDataAvailableTo": available_time_range["to"] if available_time_range else None,
            "meterReading": last_reading(METER_READING_REFERENCE_NUMBERS),
            "lastMonthPeakPower": last_reading(PEAK_POWER_REFERENCE_NUMBERS),
            "totalL1": [],
            "monthlyL1": [],
            "dailyL1": [],
            "reactiveEnergy": meter_point.has_reactive_energy,
            "totalReactive": [],
            "monthlyReactive": [],
            "dailyReactive": [],
        }
        data[meter_point.mpan] = device_data

        available: DateRange | None = meter_point.available

        if available is None:
            return []

        profile_requests: list[MeterPointProfileRequest] = []
        last_day: DateRange = DateRange(available.date_to, available.date_to)
        requests: list[ProfileRequestSpec] = [
            (ProfileType.ACTIVE_CURRENT, device_data["totalL1"], available, None),
            (ProfileType.ACTIVE_CURRENT, device_data["monthlyL1"], periods.last_month, None),
            # The statistics take the quarter-hour values of the last day from this request.
            (ProfileType.ACTIVE_CURRENT, device_data["dailyL1"], last_day, []),
        ]

        if meter_point.has_reactive_energy:
            requests += [
                (ProfileType.REACTIVE_CURRENT, device_data["totalReactive"], available, None),
                (ProfileType.REACTIVE_CURRENT, device_data["monthlyReactive"], periods.last_month, None),
                (ProfileType.REACTIVE_CURRENT, device_data["dailyReactive"], last_day, None),
            ]

        for profile_type, target, period, profile_items in requests:
            request_range: DateRange | None = available.intersection(period)

            if request_range is not None:
                profile_requests.append(
                    MeterPointProfileRequest(
                        targets=(target,),
                        date_range=request_range,
                        meter_point=meter_point,
                        profile_type=profile_type,
                        profile_items=profile_items,
                    ),
                )

        return profile_requests

    @staticmethod
    def _last_billing_period(consumptions: list[dict[str, Any]], usable: DateRange, /) -> dict[str, Any] | None:
        """Return the billing period with the latest end that starts in the used days, or `None` without one."""
        periods: list[dict[str, Any]] = [
            period for period in consumptions if date.fromisoformat(period["from"]) >= usable.date_from
        ]
        return max(periods, key=lambda period: period["to"]) if periods else None

    @classmethod
    def _monthly_peak_power(cls, meter_point: MeterPoint, meter_number: str, /) -> list[dict[str, Any]]:
        """Return the peak power of every month of the meter that starts in the used days, sorted by the first day."""
        readings: list[dict[str, Any]] = (meter_point.contract.get("monthlyPeakReadings") or {}).get("values", [])
        months: list[tuple[date, date, float]] = sorted(
            (
                cls._local_day(item["oldResult"]["timestamp"]),
                cls._local_day(item["newResult"]["timestamp"]),
                item["newResult"]["readingValue"],
            )
            for item in readings
            if item["meternumber"] == meter_number
        )

        return [
            {"from": date_from.isoformat(), "to": date_to.isoformat(), "peak": peak}
            for date_from, date_to, peak in months
            if date_from >= meter_point.usable.date_from
        ]

    @staticmethod
    def _local_day(value: str, /) -> date:
        """Return the local day of a timestamp of the portal in UTC without a time zone, e.g. `2026-06-16T22:00:00`."""
        return dt_util.as_local(datetime.fromisoformat(value).replace(tzinfo=dt_util.UTC)).date()

    def _append_energy_communities(
        self,
        data: dict[str, Any],
        meter_point: MeterPoint,
        /,
        *,
        consents_map: ConsentsMap,
        periods: ProfilePeriods,
        timeslices: dict[str, list[Timeslice]],
    ) -> list[EnergyCommunityProfileRequest]:
        """Add the energy communities of a meter point and return the requests for their consumption profiles.

        ``timeslices`` gets the timeslices with profile data of every energy community, also of hidden ones.
        """
        profile_requests: list[EnergyCommunityProfileRequest] = []

        for timeslice in meter_point.pod.get("energyCommunityData", {}).get("timeslices", []):
            # The days with profile data are those of all timeslices of the energy community, so each timeslice is
            # limited to its own days.
            profile_days: DateRange | None = DateRange(
                date.fromisoformat(timeslice["profileDataAvailableFrom"]),
                date.fromisoformat(timeslice["profileDataAvailableTo"]),
            ).intersection(DateRange(date.fromisoformat(timeslice["from"]), date.fromisoformat(timeslice["to"])))

            if profile_days is None:
                continue

            consent: dict[str, Any] = self._get_energy_community_consent(meter_point, timeslice, consents_map)

            if not consent:
                continue

            device_key: str = f"{meter_point.mpan}_{consent['serviceProvider']}"
            # The statistics have all days of every energy community, also of hidden ones.
            timeslices.setdefault(device_key, []).append(
                Timeslice(meter_point=meter_point, data=timeslice, available=profile_days),
            )
            available: DateRange | None = profile_days.intersection(meter_point.usable)

            if available is None or not self._is_shown(consent):
                continue

            self._create_energy_community(data, device_key, meter_point, consent=consent, timeslice=timeslice)
            profile_requests += self._get_energy_community_profile_requests(
                data[device_key],
                Timeslice(meter_point=meter_point, data=timeslice, available=available),
                periods=periods,
            )

        return profile_requests

    def _get_energy_community_consent(
        self,
        meter_point: MeterPoint,
        timeslice: dict[str, Any],
        consents_map: ConsentsMap,
        /,
    ) -> dict[str, Any]:
        """Return the consent of the energy community of a timeslice, or an empty dict and warn once without one."""
        consent: dict[str, Any] = self._get_consent(consents_map, meter_point.mpan, timeslice["energyCommunityId"])

        if not consent:
            # The ID and the name of the energy community are customer data, so they are not logged.
            self._warn_once(
                f"missing_consent_{timeslice['energyCommunityId']}",
                "No consent found for an energy community, skipping it",
            )
            return {}

        self._warning_resolved(f"missing_consent_{timeslice['energyCommunityId']}")
        return consent

    def _is_shown(self, consent: dict[str, Any], /) -> bool:
        """Return whether the energy community of a consent is shown as a device."""
        if consent["status"] == ConsentStatus.REVOKED.value and not self.show_revoked_energy_communities:
            _LOGGER.debug("Skipping a revoked energy community")
            return False

        return True

    @staticmethod
    def _create_energy_community(
        data: dict[str, Any],
        device_key: str,
        meter_point: MeterPoint,
        /,
        *,
        consent: dict[str, Any],
        timeslice: dict[str, Any],
    ) -> None:
        """Add the device data of the energy community of a timeslice, once for all its timeslices."""
        data.setdefault(
            device_key,
            {
                "meterPointName": meter_point.name,
                "meterPointAdministrationNumber": meter_point.mpan,
                "deviceId": timeslice["energyCommunityId"],
                "deviceName": timeslice["energyCommunityName"],
                "deviceType": ENERGY_COMMUNITY_DEVICE_TYPES[meter_point.device_type],
                "totalL2": [],
                "monthlyL2": [],
                "totalL3": [],
                "monthlyL3": [],
                "contributionPercentage": consent.get("contributionPercentage"),
                "status": consent.get("status"),
                "validFrom": consent["validThrough"]["from"],
            },
        )

    @staticmethod
    def _get_consent(consents_map: ConsentsMap, mpan: str, energy_community_id: str, /) -> dict[str, Any]:
        """Return the consent of an energy community at a meter point, or an empty dict if there is none."""
        # The energy community ID contains the service provider code of the consent at a fixed position.
        # Only match there, so a code that also appears elsewhere in the ID does not match.
        return next(
            (
                consent
                for consent in consents_map.get(mpan, [])
                if energy_community_id[ENERGY_COMMUNITY_ID_SERVICE_PROVIDER] == consent["serviceProvider"]
            ),
            {},
        )

    @staticmethod
    def _get_energy_community_profile_requests(
        energy_community: dict[str, Any],
        timeslice: Timeslice,
        /,
        *,
        periods: ProfilePeriods,
    ) -> list[EnergyCommunityProfileRequest]:
        """Return the profile requests of a timeslice.

        - ``totalL2``: L1/L2 profile up to the cutoff
        - ``monthlyL2``: L1/L2 profile of the previous month
        - ``totalL3``: complete L1/L2/L3 profile
        - ``monthlyL3``: complete L1/L2/L3 profile of the previous month
        """
        available: DateRange = timeslice.available
        up_to_cutoff: DateRange | None = available.intersection(DateRange(date.min, periods.cutoff))
        whole_last_month: DateRange | None = available.intersection(periods.last_month)
        # The L1/L2 profile of the previous month also ends at the cutoff, the L1/L2 data after it is not available yet.
        last_month: DateRange | None = (
            up_to_cutoff.intersection(whole_last_month) if up_to_cutoff and whole_last_month else None
        )
        profile_requests: list[EnergyCommunityProfileRequest] = []

        if up_to_cutoff is not None:
            # If all data is older than the cutoff, the L1/L2 profile is also the complete profile.
            profile_requests.append(
                EnergyCommunityProfileRequest(
                    timeslice=timeslice,
                    targets=(
                        (energy_community["totalL2"], energy_community["totalL3"])
                        if up_to_cutoff == available
                        else (energy_community["totalL2"],)
                    ),
                    date_range=up_to_cutoff,
                ),
            )

        if last_month is not None:
            # If the whole previous month is older than the cutoff, the L1/L2 profile is also the complete profile.
            profile_requests.append(
                EnergyCommunityProfileRequest(
                    timeslice=timeslice,
                    targets=(
                        (energy_community["monthlyL2"], energy_community["monthlyL3"])
                        if last_month == whole_last_month
                        else (energy_community["monthlyL2"],)
                    ),
                    date_range=last_month,
                ),
            )

        if whole_last_month is not None and whole_last_month != last_month:
            profile_requests.append(
                EnergyCommunityProfileRequest(
                    timeslice=timeslice,
                    targets=(energy_community["monthlyL3"],),
                    date_range=whole_last_month,
                ),
            )

        if available.date_to > periods.cutoff:
            profile_requests.append(
                EnergyCommunityProfileRequest(
                    timeslice=timeslice,
                    targets=(energy_community["totalL3"],),
                    date_range=available,
                ),
            )

        return profile_requests

    async def _async_fetch_energy_community_profile(
        self,
        request: EnergyCommunityProfileRequest,
        /,
    ) -> list[dict[str, Any]]:
        """Fetch the consumption profile of an energy community timeslice."""
        return await self._async_fetch_timeslice_profile(request.timeslice, request.date_range)

    async def _async_fetch_timeslice_profile(
        self,
        timeslice: Timeslice,
        date_range: DateRange,
        /,
        *,
        granularity: Granularity | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch the consumption profile of a timeslice, in its resolution or the given one."""
        date_from: str = date_range.date_from.isoformat()
        date_to: str = date_range.date_to.isoformat()
        # The portal lists a profile type once per section with data, but returns the values of the whole time range
        # for each requested profile, so each type is requested once.
        granularities: dict[str, str] = {
            profile["profileType"]: granularity.value if granularity else profile["granularity"]
            for profile in timeslice.data["profiles"]
        }

        consumptions_profile: list[dict[str, Any]] = await self.api.consumptions_profile_active(
            pods=[
                ConsumptionsProfilePod(
                    contract_account_number=timeslice.meter_point.contract_account_number,
                    profile_type=profile_type,
                    best_available_granularity=granularity,
                    energy_community_id=timeslice.data["energyCommunityId"],
                    meter_point_administration_number=timeslice.meter_point.mpan,
                    date_from=date_from,
                    date_to=date_to,
                )
                for profile_type, granularity in granularities.items()
            ],
        )

        for item in consumptions_profile:
            # Without data for the time range, the API returns no energy community information.
            item["energyCommunityName"] = timeslice.data["energyCommunityName"]
            item["energyCommunityId"] = timeslice.data["energyCommunityId"]

            # The time range returned by the API is not valid, use the requested one.
            item["from"] = date_from
            item["to"] = date_to

        return consumptions_profile

    async def _async_fetch_meter_point_profile(self, request: MeterPointProfileRequest, /) -> list[dict[str, Any]]:
        """Fetch the L1 consumption profile of a meter point."""
        consumptions_profile: list[dict[str, Any]] = await self._async_fetch_l1_profile(
            request.meter_point,
            request.date_range,
            granularity=Granularity.QUARTER_OF_AN_HOUR,
            profile_type=request.profile_type,
        )

        if request.profile_items is not None:
            request.profile_items.extend(consumptions_profile)

        # The single values of the profile would make the device data large, only the statistics use them.
        return [{key: value for key, value in item.items() if key != "profileValues"} for item in consumptions_profile]

    async def _async_fetch_l1_profile(
        self,
        meter_point: MeterPoint,
        date_range: DateRange,
        /,
        *,
        granularity: Granularity,
        profile_type: ProfileType = ProfileType.ACTIVE_CURRENT,
    ) -> list[dict[str, Any]]:
        """Fetch the L1 consumption profile of a meter point with the best available resolution up to the given one."""
        consumptions_profile: list[dict[str, Any]] = await self.api.consumptions_profile_active(
            pods=[
                ConsumptionsProfilePod(
                    contract_account_number=meter_point.contract_account_number,
                    profile_type=profile_type,
                    # The portal chooses the resolution from the length of the time range.
                    best_available_granularity=granularity,
                    meter_point_administration_number=meter_point.mpan,
                    date_from=date_range.date_from.isoformat(),
                    date_to=date_range.date_to.isoformat(),
                ),
            ],
        )
        return consumptions_profile

    async def _async_fetch_energy_community_data(self) -> dict[str, Any]:
        """Return the previous data with the current contribution factors and statuses of the energy communities."""
        consents_map: ConsentsMap = await self._async_fetch_consents_map()
        data: dict[str, Any] = dict(self.data)

        for device_identifier, device_data in self.data.items():
            if device_data["deviceType"] not in ENERGY_COMMUNITY_DEVICE_TYPES.values():
                continue

            consent: dict[str, Any] = self._get_consent(
                consents_map,
                device_data["meterPointAdministrationNumber"],
                device_data["deviceId"],
            )

            # Keep the previous values, the next full update removes the energy community if its consent is gone.
            if not consent:
                continue

            data[device_identifier] = device_data | {
                "contributionPercentage": consent.get("contributionPercentage"),
                "status": consent.get("status"),
                "validFrom": consent["validThrough"]["from"],
            }

        _LOGGER.debug("Updated energy community data")
        return data
