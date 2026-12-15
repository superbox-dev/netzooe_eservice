# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Support for the Netz OÖ eService sensors."""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import replace
from datetime import date
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import Literal

from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.components.sensor import SensorEntity
from homeassistant.components.sensor import SensorEntityDescription
from homeassistant.components.sensor import SensorStateClass
from homeassistant.const import PERCENTAGE
from homeassistant.const import EntityCategory
from homeassistant.const import UnitOfEnergy
from homeassistant.const import UnitOfPower
from homeassistant.const import UnitOfReactiveEnergy
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util
from netzooe_eservice_api.constants import ConsentStatus
from netzooe_eservice_api.constants import Granularity
from netzooe_eservice_api.constants import ProfileType

from .const import ATTRIBUTE_PRECISION
from .const import DOMAIN
from .const import ENERGY_COMMUNITY_PROFILE_TYPES
from .const import QUARTER_HOURS_PER_HOUR
from .const import SNAP_STATUS_OPTIONS
from .const import STATUS_OPTIONS
from .const import DeviceType
from .const import ProfileTypes
from .entity import NetzOOEeServiceEntity
from .util import short_device_id

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Mapping

    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.device_registry import DeviceInfo
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
    from homeassistant.helpers.typing import StateType

    from .coordinator import NetzOOEeServiceConfigEntry
    from .coordinator import NetzOOEeServiceDataUpdateCoordinator

PARALLEL_UPDATES: Final[int] = 0


type Direction = Literal["import", "export"]
# Profile type whose values are added and the optional one whose values are subtracted.


class NetzOOEeServiceSensorEntity(NetzOOEeServiceEntity, SensorEntity):
    """Netz OÖ eService sensor entity."""

    entity_description: NetzOOEeServiceSensorEntityDescription
    # The timeline grows with every timeslice, so it is not stored in the database.
    _unrecorded_attributes: frozenset[str] = frozenset({"timeline"})

    def __init__(
        self,
        coordinator: NetzOOEeServiceDataUpdateCoordinator,
        description: NetzOOEeServiceSensorEntityDescription,
        entry: NetzOOEeServiceConfigEntry,
        device_identifier: str,
    ) -> None:
        """Initialize the entity."""
        self.entity_description = description

        super().__init__(
            coordinator,
            entry=entry,
            device_identifier=device_identifier,
        )

        self._attr_unique_id = f"{self.device_identifier}_{self.entity_description.key}".lower()
        self.entity_id: str = f"{SENSOR_DOMAIN}.{DOMAIN}_{self._attr_unique_id}"

    @property
    def native_value(self) -> StateType | date:
        """Return the state of the sensor."""
        return self.entity_description.value_fn(self.data)

    @property
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """Return extra state attributes."""
        return self.entity_description.extra_state_attributes_fn(self.data)


class NetzOOEeServiceEnergyCommunitySensorEntity(NetzOOEeServiceSensorEntity):
    """Netz OÖ eService energy community sensor entity."""

    @property
    def device_name(self) -> str:
        """Return the name of the device."""
        return (
            f"{self.data['meterPointName']}: {self.data['deviceName']} "
            f"({short_device_id(self.data['meterPointAdministrationNumber'])})"
        )

    @property
    def device_info(self) -> DeviceInfo:
        """Return the device info, linked to the device of the meter point."""
        device_info: DeviceInfo = super().device_info
        device_info["via_device_id"] = dr.async_get_device_id_by_identifier(
            self.hass,
            (DOMAIN, self.data["meterPointAdministrationNumber"]),
            config_entry_id=self.entry.entry_id,
        )
        return device_info


class NetzOOEeServiceAggregatedSensorEntity(NetzOOEeServiceSensorEntity):
    """Meter point sensor entity with the total of all energy communities of the meter point."""

    @property
    def native_value(self) -> float:
        """Return the sum of the values of all active (or, if shown, all) energy communities of the meter point."""
        prefix: str = f"{self.device_identifier}_"

        return sum(
            (
                value
                for device_identifier, data in self.coordinator.data.items()
                if device_identifier.startswith(prefix)
                and (data["status"] == ConsentStatus.ACTIVE.value or self.coordinator.show_revoked_energy_communities)
                and isinstance(value := self.entity_description.value_fn(data), float)
            ),
            start=0.0,
        )


class NetzOOEeServiceMeterPointProfileSensorEntity(NetzOOEeServiceSensorEntity):
    """Meter point sensor entity with the L1 profile of a time range."""

    # The timeline has one entry per section of the profile, so it stays small and is recorded.
    _unrecorded_attributes: frozenset[str] = frozenset()

    @property
    def available(self) -> bool:
        """Return whether the sensor is available, it is not without profile data."""
        return super().available and self.native_value is not None


def _no_attributes(_data: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """Return no extra state attributes."""
    return None


@dataclass(frozen=True, kw_only=True)
class NetzOOEeServiceSensorEntityDescription(SensorEntityDescription):
    """Class describing Netz OÖ eService sensor entities."""

    entity_class: type[NetzOOEeServiceSensorEntity] = NetzOOEeServiceSensorEntity
    # Returns the state from the device data.
    value_fn: Callable[[Mapping[str, Any]], StateType | date]
    # Returns the extra state attributes from the device data.
    extra_state_attributes_fn: Callable[[Mapping[str, Any]], Mapping[str, Any] | None] = _no_attributes
    # Returns whether the sensor is added for the device data, e.g. only for meter points with the values.
    exists_fn: Callable[[Mapping[str, Any]], bool] = lambda _data: True


def _status(data: Mapping[str, Any]) -> str | None:
    """Return the status of the consent, or `None` if it is missing or unknown."""
    status: str = (data["status"] or "").lower()
    return status if status in STATUS_OPTIONS else None


def _snap_status(data: Mapping[str, Any]) -> str | None:
    """Return the SNAP status of the meter point, or `None` if it is missing or unknown."""
    status: str = (data["snapStatus"] or "").lower()
    return status if status in SNAP_STATUS_OPTIONS else None


def _date(value: str | None) -> date | None:
    """Return the date of an ISO date string, or `None` if it is missing."""
    return date.fromisoformat(value) if value else None


def _round(value: float | None) -> float | None:
    """Return a number of an extra state attribute rounded to `ATTRIBUTE_PRECISION` decimal places."""
    return round(value, ATTRIBUTE_PRECISION) if value is not None else None


def _sum_by_type(items: list[dict[str, Any]], target_type: ProfileType) -> float:
    """Return the sum of all profile values of the given type."""
    # Start with a float, the portal may return whole numbers as integers.
    total: float = sum((item["sum"]["value"] for item in items if item["type"] == target_type.value), start=0.0)
    return total


def _timeline_by_type(
    items: list[dict[str, Any]],
    target_type: ProfileType,
    /,
    *,
    with_statistics: bool,
) -> list[dict[str, Any]]:
    """Return the time ranges of all profile values of the given type, optionally with the values of the portal."""
    return [
        {"from": item["from"], "to": item["to"]} | (_profile_statistics(item) if with_statistics else {})
        for item in items
        if item["type"] == target_type.value
    ]


def _local_date(value: str) -> str:
    """Return the local date of an ISO timestamp of the portal, without a time zone it is already local time."""
    return dt_util.as_local(dt_util.parse_datetime(value, raise_on_error=True)).date().isoformat()


def _local_timestamp(value: str | None) -> str | None:
    """Return the local ISO timestamp of a timestamp of the portal (UTC), or `None` if it is missing."""
    return dt_util.as_local(dt_util.parse_datetime(value, raise_on_error=True)).isoformat() if value else None


def _resolution(value: str | None) -> str | None:
    """Return the resolution of a profile section, or `None` if it is missing or unknown."""
    try:
        return Granularity(value).value.lower()
    except ValueError:
        return None


def _timeline_entry(item: Mapping[str, Any]) -> dict[str, Any]:
    """Return the timeline entry of a section of an L1 profile."""
    return {"from": _local_date(item["from"]), "to": _local_date(item["to"])} | _profile_statistics(item)


def _profile_statistics(item: Mapping[str, Any]) -> dict[str, Any]:
    """Return the sum, average, maximum and minimum of a profile as returned by the portal."""
    maximum: Mapping[str, Any] = item.get("maximum") or {}
    minimum: Mapping[str, Any] = item.get("minimum") or {}

    return {
        "resolution": _resolution(item.get("granularity")),
        "sum": _round(item["sum"]["value"]),
        "average": _round((item.get("average") or {}).get("value")),
        "maximum": _round(maximum.get("value")),
        "maximum_timestamp": _local_timestamp(maximum.get("dateTime")),
        "minimum": _round(minimum.get("value")),
        "minimum_timestamp": _local_timestamp(minimum.get("dateTime")),
    }


def _profile_sum_description(
    key: str,
    profile: str,
    /,
    *,
    device_class: SensorDeviceClass,
    unit: str,
    exists_fn: Callable[[Mapping[str, Any]], bool] = lambda _data: True,
) -> NetzOOEeServiceSensorEntityDescription:
    """Return the sensor with the sum of all sections of an L1 profile of a meter point."""

    def value(data: Mapping[str, Any]) -> float | None:
        """Return the sum of all sections, or `None` without profile data."""
        items: list[dict[str, Any]] = data[profile]

        if not items:
            return None

        # Start with a float, the portal may return whole numbers as integers.
        total: float = sum((item["sum"]["value"] for item in items), start=0.0)
        return total

    def attributes(data: Mapping[str, Any]) -> Mapping[str, Any]:
        """Return the timeline with one entry per section of the profile."""
        timeline: list[dict[str, Any]] = sorted(
            (_timeline_entry(item) for item in data[profile]),
            key=lambda entry: entry["from"],
        )
        return {"timeline": timeline}

    return NetzOOEeServiceSensorEntityDescription(
        entity_class=NetzOOEeServiceMeterPointProfileSensorEntity,
        device_class=device_class,
        key=key,
        native_unit_of_measurement=unit,
        state_class=SensorStateClass.TOTAL,
        translation_key=key,
        value_fn=value,
        extra_state_attributes_fn=attributes,
        exists_fn=exists_fn,
    )


def _meter_point_profile_descriptions(direction: Direction, /) -> list[NetzOOEeServiceSensorEntityDescription]:
    """Return the sensors with the L1 profile of all data, the previous month and the last day of a meter point."""
    return [
        _profile_sum_description(key, profile, device_class=SensorDeviceClass.ENERGY, unit=UnitOfEnergy.KILO_WATT_HOUR)
        for key, profile in (
            (f"{direction}_l1", "totalL1"),
            (f"last_month_{direction}_l1", "monthlyL1"),
            (f"last_day_{direction}_l1", "dailyL1"),
        )
    ]


def _reactive_energy_descriptions() -> list[NetzOOEeServiceSensorEntityDescription]:
    """Return the sensors with the reactive energy of all data, the previous month and the last day of a meter point.

    Only meter points with the reactive energy in the portal have them, the portal returns it in kvarh (`KAH`).
    """
    return [
        _profile_sum_description(
            key,
            profile,
            device_class=SensorDeviceClass.REACTIVE_ENERGY,
            unit=UnitOfReactiveEnergy.KILO_VOLT_AMPERE_REACTIVE_HOUR,
            exists_fn=lambda data: bool(data["reactiveEnergy"]),
        )
        for key, profile in (
            ("reactive_energy", "totalReactive"),
            ("last_month_reactive_energy", "monthlyReactive"),
            ("last_day_reactive_energy", "dailyReactive"),
        )
    ]


def _trend_descriptions(key: Literal["monthly", "yearly"], /) -> list[NetzOOEeServiceSensorEntityDescription]:
    """Return the sensors of the monthly or yearly consumption trend of a meter point."""
    trend: str = f"{key}Trend"

    def period(name: str, consumption: str) -> NetzOOEeServiceSensorEntityDescription:
        """Return the consumption sensor of one period of the trend."""

        def value(data: Mapping[str, Any]) -> float | None:
            """Return the energy of the period, or `None` without the trend."""
            return data[trend][consumption]["sum"] if data[trend] else None

        def attributes(data: Mapping[str, Any]) -> Mapping[str, Any]:
            """Return the energy per day, the number of days and the time range of the period."""
            if not data[trend]:
                return {}

            return {
                "per_day": _round(data[trend][consumption]["perDay"]),
                "days": data[trend][consumption]["days"],
                "from": data[trend][consumption]["from"],
                "to": data[trend][consumption]["to"],
            }

        return NetzOOEeServiceSensorEntityDescription(
            device_class=SensorDeviceClass.ENERGY,
            key=f"{key}_trend_{name}",
            native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
            state_class=SensorStateClass.TOTAL,
            translation_key=f"{key}_trend_{name}",
            value_fn=value,
            extra_state_attributes_fn=attributes,
        )

    def change(data: Mapping[str, Any]) -> float | None:
        """Return the change of the new period compared to the old one in percent, or `None` without the trend."""
        if not data[trend]:
            return None

        new: float = data[trend]["consumptionNew"]["sum"]
        old: float = data[trend]["consumptionOld"]["sum"]
        return (new - old) / old * 100 if old > 0 else 0

    return [
        period("new", "consumptionNew"),
        period("old", "consumptionOld"),
        NetzOOEeServiceSensorEntityDescription(
            key=f"{key}_trend",
            native_unit_of_measurement=PERCENTAGE,
            suggested_display_precision=2,
            translation_key=f"{key}_trend",
            value_fn=change,
        ),
    ]


def _energy_community_descriptions(
    direction: Direction,
    /,
    *,
    energy_community: ProfileTypes,
    supplier: ProfileTypes,
) -> list[NetzOOEeServiceSensorEntityDescription]:
    """Return the energy community and supplier sensors of an energy community.

    ``energy_community`` and ``supplier`` are the profile types whose values are added and subtracted.
    Only the energy community sensors have the name and ID of the energy community as attributes.
    """

    def description(
        key: str,
        profile: str,
        types: ProfileTypes,
        /,
        *,
        with_name: bool,
    ) -> NetzOOEeServiceSensorEntityDescription:
        """Return the sensor with the sum of the given profile types of a profile."""
        positive_type, negative_type = types

        def value(data: Mapping[str, Any]) -> float:
            """Return the sum of the positive profile type minus the negative one."""
            total: float = _sum_by_type(data[profile], positive_type)
            return total - _sum_by_type(data[profile], negative_type) if negative_type else total

        def attributes(data: Mapping[str, Any]) -> Mapping[str, Any]:
            """Return the timeline and, for energy community sensors, the name and ID of the energy community."""
            items: list[dict[str, Any]] = data[profile]

            if not items:
                return {}

            name: dict[str, Any] = (
                {"name": items[0]["energyCommunityName"], "id": items[0]["energyCommunityId"]} if with_name else {}
            )
            # The portal only returns the average, maximum and minimum of a single profile type, not of a difference.
            return name | {
                "timeline": _timeline_by_type(items, positive_type, with_statistics=negative_type is None),
            }

        return NetzOOEeServiceSensorEntityDescription(
            entity_class=NetzOOEeServiceEnergyCommunitySensorEntity,
            device_class=SensorDeviceClass.ENERGY,
            key=key,
            native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
            state_class=SensorStateClass.TOTAL,
            translation_key=key,
            value_fn=value,
            extra_state_attributes_fn=attributes,
        )

    return [
        description(f"{prefix}{kind}_{direction}_{level}", profile, types, with_name=kind == "energy_community")
        for prefix, profile, level in (
            ("", "totalL2", "l2"),
            ("", "totalL3", "l3"),
            ("last_month_", "monthlyL2", "l2"),
            ("last_month_", "monthlyL3", "l3"),
        )
        for kind, types in (("energy_community", energy_community), ("supplier", supplier))
    ]


def _aggregated_descriptions(
    descriptions: list[NetzOOEeServiceSensorEntityDescription],
    /,
) -> list[NetzOOEeServiceSensorEntityDescription]:
    """Return the meter point sensors with the totals of the given energy community sensors."""
    return [
        replace(
            description,
            entity_class=NetzOOEeServiceAggregatedSensorEntity,
            entity_registry_enabled_default=False,
            extra_state_attributes_fn=_no_attributes,
        )
        for description in descriptions
    ]


def _peak_power_description(direction: Direction, /) -> NetzOOEeServiceSensorEntityDescription:
    """Return the sensor with the maximum power of the previous month of a meter point.

    Only the import sensor has the peak power of every month as timeline, the portal has none for the export.
    """

    def attributes(data: Mapping[str, Any]) -> Mapping[str, Any]:
        """Return the time of the maximum, the meter number and, for the import, the monthly timeline."""
        timeline: dict[str, Any] = (
            {"timeline": [month | {"peak": _round(month["peak"])} for month in data["monthlyPeakPower"]]}
            if direction == "import"
            else {}
        )
        return {
            "timestamp": data["lastMonthPeakPower"].get("newResult", {}).get("timestamp"),
            "meter_number": data["meterNumber"],
        } | timeline

    return NetzOOEeServiceSensorEntityDescription(
        device_class=SensorDeviceClass.POWER,
        key=f"last_month_peak_{direction}_power",
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key=f"last_month_peak_{direction}_power",
        value_fn=lambda data: data["lastMonthPeakPower"].get("newResult", {}).get("readingValue"),
        extra_state_attributes_fn=attributes,
    )


def _last_billing_period_description(direction: Direction, /) -> NetzOOEeServiceSensorEntityDescription:
    """Return the sensor with the energy of the last billing period of a meter point."""

    def value(data: Mapping[str, Any]) -> float | None:
        """Return the energy of the last billing period, or `None` without one."""
        period: Mapping[str, Any] | None = data["lastBillingPeriod"]
        return period["value"] if period else None

    def attributes(data: Mapping[str, Any]) -> Mapping[str, Any]:
        """Return the time range, the number of days and the energy per day of the last billing period."""
        period: Mapping[str, Any] | None = data["lastBillingPeriod"]

        if not period:
            return {}

        return {
            "per_day": _round(period["consumptionPerDay"]),
            "days": period["nrOfDays"],
            "from": period["from"],
            "to": period["to"],
        }

    return NetzOOEeServiceSensorEntityDescription(
        device_class=SensorDeviceClass.ENERGY,
        key=f"last_billing_period_{direction}",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL,
        translation_key=f"last_billing_period_{direction}",
        value_fn=value,
        extra_state_attributes_fn=attributes,
    )


def _last_day_peak_power_description(direction: Direction, /) -> NetzOOEeServiceSensorEntityDescription:
    """Return the sensor with the peak power of the last day with profile data of a meter point."""

    def maximum(data: Mapping[str, Any]) -> Mapping[str, Any] | None:
        """Return the highest quarter-hour maximum of the last day, or `None` without quarter-hour values."""
        maxima: list[Mapping[str, Any]] = [
            item["maximum"]
            for item in data["dailyL1"]
            if item.get("granularity") == Granularity.QUARTER_OF_AN_HOUR.value and item.get("maximum")
        ]
        return max(maxima, key=lambda item: item["value"]) if maxima else None

    def value(data: Mapping[str, Any]) -> float | None:
        """Return the energy of the highest quarter of an hour as average power in kW."""
        peak: Mapping[str, Any] | None = maximum(data)
        return peak["value"] * QUARTER_HOURS_PER_HOUR if peak else None

    def attributes(data: Mapping[str, Any]) -> Mapping[str, Any]:
        """Return the start of the highest quarter of an hour in local time."""
        peak: Mapping[str, Any] | None = maximum(data)
        return {"timestamp": _local_timestamp(peak.get("dateTime")) if peak else None}

    return NetzOOEeServiceSensorEntityDescription(
        device_class=SensorDeviceClass.POWER,
        key=f"last_day_peak_{direction}_power",
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key=f"last_day_peak_{direction}_power",
        value_fn=value,
        extra_state_attributes_fn=attributes,
    )


def _permitted_power_description(direction: Direction, /) -> NetzOOEeServiceSensorEntityDescription:
    """Return the sensor with the maximum permitted power of a meter point."""

    def value(data: Mapping[str, Any]) -> float | None:
        """Return the permitted power, like the portal `0` is unknown on household meter points."""
        power: float | None = data["permittedPower"]
        return (power or None) if direction == "import" else power

    return NetzOOEeServiceSensorEntityDescription(
        device_class=SensorDeviceClass.POWER,
        key=f"permitted_{direction}_power",
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        translation_key=f"permitted_{direction}_power",
        value_fn=value,
    )


SENSOR_DEFAULT_TYPES: Final[list[NetzOOEeServiceSensorEntityDescription]] = [
    *_reactive_energy_descriptions(),
    NetzOOEeServiceSensorEntityDescription(
        key="scale_type",
        translation_key="scale_type",
        value_fn=lambda data: data["scaleType"],
    ),
    NetzOOEeServiceSensorEntityDescription(
        device_class=SensorDeviceClass.ENERGY,
        key="meter_reading",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        translation_key="meter_reading",
        value_fn=lambda data: data["meterReading"].get("newResult", {}).get("readingValue"),
        extra_state_attributes_fn=lambda data: {
            "timestamp": data["meterReading"].get("newResult", {}).get("timestamp"),
            "meter_number": data["meterNumber"],
        },
    ),
    NetzOOEeServiceSensorEntityDescription(
        key="supplier",
        translation_key="supplier",
        value_fn=lambda data: data["supplier"]["name"],
        extra_state_attributes_fn=lambda data: {
            "id": data["supplier"].get("id"),
            "contract_start": data["contractStart"],
        },
    ),
    NetzOOEeServiceSensorEntityDescription(
        device_class=SensorDeviceClass.DATE,
        entity_category=EntityCategory.DIAGNOSTIC,
        key="profile_data_available_to",
        translation_key="profile_data_available_to",
        value_fn=lambda data: _date(data["profileDataAvailableTo"]),
    ),
    *_trend_descriptions("monthly"),
    *_trend_descriptions("yearly"),
]

SENSOR_ENERGY_COMMUNITY_DEFAULT_TYPES: Final[list[NetzOOEeServiceSensorEntityDescription]] = [
    NetzOOEeServiceSensorEntityDescription(
        entity_class=NetzOOEeServiceEnergyCommunitySensorEntity,
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
        key="status",
        options=STATUS_OPTIONS,
        translation_key="status",
        value_fn=_status,
        extra_state_attributes_fn=lambda data: {"valid_from": data["validFrom"]},
    ),
    NetzOOEeServiceSensorEntityDescription(
        entity_class=NetzOOEeServiceEnergyCommunitySensorEntity,
        entity_category=EntityCategory.DIAGNOSTIC,
        key="contribution_factor",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="contribution_factor",
        value_fn=lambda data: data["contributionPercentage"],
    ),
]

SENSOR_ENERGY_COMMUNITY_IMPORT_TYPES: Final[list[NetzOOEeServiceSensorEntityDescription]] = (
    _energy_community_descriptions(
        "import",
        energy_community=ENERGY_COMMUNITY_PROFILE_TYPES["import"]["energy_community"],
        supplier=ENERGY_COMMUNITY_PROFILE_TYPES["import"]["supplier"],
    )
)

SENSOR_ENERGY_COMMUNITY_EXPORT_TYPES: Final[list[NetzOOEeServiceSensorEntityDescription]] = (
    _energy_community_descriptions(
        "export",
        energy_community=ENERGY_COMMUNITY_PROFILE_TYPES["export"]["energy_community"],
        supplier=ENERGY_COMMUNITY_PROFILE_TYPES["export"]["supplier"],
    )
)

SENSOR_METER_POINT_IMPORT_TYPES: Final[list[NetzOOEeServiceSensorEntityDescription]] = [
    *_meter_point_profile_descriptions("import"),
    *_aggregated_descriptions(SENSOR_ENERGY_COMMUNITY_IMPORT_TYPES),
    _peak_power_description("import"),
    _last_day_peak_power_description("import"),
    _last_billing_period_description("import"),
    _permitted_power_description("import"),
    NetzOOEeServiceSensorEntityDescription(
        device_class=SensorDeviceClass.ENUM,
        key="snap_status",
        options=SNAP_STATUS_OPTIONS,
        translation_key="snap_status",
        value_fn=_snap_status,
    ),
]

SENSOR_METER_POINT_EXPORT_TYPES: Final[list[NetzOOEeServiceSensorEntityDescription]] = [
    *_meter_point_profile_descriptions("export"),
    *_aggregated_descriptions(SENSOR_ENERGY_COMMUNITY_EXPORT_TYPES),
    _peak_power_description("export"),
    _last_day_peak_power_description("export"),
    _last_billing_period_description("export"),
    _permitted_power_description("export"),
]

SENSOR_TYPES: Final[dict[str, list[NetzOOEeServiceSensorEntityDescription]]] = {
    DeviceType.METER_POINT_IMPORT.value: SENSOR_DEFAULT_TYPES + SENSOR_METER_POINT_IMPORT_TYPES,
    DeviceType.METER_POINT_EXPORT.value: SENSOR_DEFAULT_TYPES + SENSOR_METER_POINT_EXPORT_TYPES,
    DeviceType.ENERGY_COMMUNITY_IMPORT.value: SENSOR_ENERGY_COMMUNITY_DEFAULT_TYPES
    + SENSOR_ENERGY_COMMUNITY_IMPORT_TYPES,
    DeviceType.ENERGY_COMMUNITY_EXPORT.value: SENSOR_ENERGY_COMMUNITY_DEFAULT_TYPES
    + SENSOR_ENERGY_COMMUNITY_EXPORT_TYPES,
}


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001
    entry: NetzOOEeServiceConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors of all devices from a config entry and add the sensors of new devices after updates."""
    coordinator: NetzOOEeServiceDataUpdateCoordinator = entry.runtime_data
    known_device_identifiers: set[str] = set()

    @callback
    def async_add_new_devices() -> None:
        """Add the sensors of the devices that are not known yet."""
        device_identifiers: set[str] = set(coordinator.data)
        new_device_identifiers: set[str] = device_identifiers - known_device_identifiers

        # Removed devices are forgotten, so their sensors are added again if they come back.
        known_device_identifiers.intersection_update(device_identifiers)
        known_device_identifiers.update(new_device_identifiers)

        if not new_device_identifiers:
            return

        async_add_entities(
            description.entity_class(
                coordinator,
                description=description,
                entry=entry,
                device_identifier=device_identifier,
            )
            for device_identifier, data in coordinator.data.items()
            if device_identifier in new_device_identifiers
            for description in SENSOR_TYPES[data["deviceType"]]
            if description.exists_fn(data)
        )

    async_add_new_devices()
    entry.async_on_unload(coordinator.async_add_listener(async_add_new_devices))
