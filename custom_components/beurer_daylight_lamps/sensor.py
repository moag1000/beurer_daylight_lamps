"""Sensor platform for Beurer Daylight Lamps."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    UnitOfTime,
)
from homeassistant.core import callback
from homeassistant.helpers.device_registry import (
    CONNECTION_BLUETOOTH,
    DeviceInfo,
    format_mac,
)
from homeassistant.helpers.entity import EntityCategory  # type: ignore[attr-defined]
from homeassistant.helpers.event import async_track_state_added_domain
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .config_flow import CONF_THERAPY_GOAL, DEFAULT_THERAPY_GOAL
from .const import DOMAIN, VERSION, detect_model
from .coordinator import BeurerDataUpdateCoordinator
from .therapy_hub import (
    goal_progress_for,
    hub_device_info,
    is_hub_entry,
    lamp_entries,
    today_minutes_for,
    week_minutes_for,
)

if TYPE_CHECKING:
    from datetime import datetime
    from typing import Any

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import Event, HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback
    from homeassistant.helpers.event import EventStateChangedData

    from .data import BeurerConfigEntry

SENSOR_DESCRIPTIONS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        key="rssi",
        translation_key="rssi",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    SensorEntityDescription(
        key="last_notification",
        translation_key="last_notification",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=True,
    ),
    SensorEntityDescription(
        key="last_time_sync",
        translation_key="last_time_sync",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=True,
    ),
)

SIMULATION_PROGRESS_DESCRIPTION = SensorEntityDescription(
    key="simulation_progress",
    translation_key="simulation_progress",
    native_unit_of_measurement=PERCENTAGE,
)

# Therapy tracking sensors (lifestyle/wellness feature, NOT medical)
THERAPY_SENSOR_DESCRIPTIONS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        key="therapy_today",
        translation_key="therapy_today",
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfTime.MINUTES,
    ),
    SensorEntityDescription(
        key="therapy_week",
        translation_key="therapy_week",
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfTime.MINUTES,
    ),
    SensorEntityDescription(
        key="therapy_progress",
        translation_key="therapy_progress",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
    ),
)

# Connection health sensors (diagnostic)
CONNECTION_HEALTH_SENSOR_DESCRIPTIONS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        key="reconnect_count",
        translation_key="reconnect_count",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    SensorEntityDescription(
        key="command_success_rate",
        translation_key="command_success_rate",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    SensorEntityDescription(
        key="connection_uptime",
        translation_key="connection_uptime",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
)

# Per-person sensors of the Therapy Hub (the key is also the unique id prefix)
PERSON_SENSOR_DESCRIPTIONS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        key="therapy_today",
        translation_key="person_therapy_today",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfTime.MINUTES,
    ),
    SensorEntityDescription(
        key="therapy_week",
        translation_key="person_therapy_week",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfTime.MINUTES,
    ),
    SensorEntityDescription(
        key="therapy_progress",
        translation_key="person_therapy_progress",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
    ),
)


def _person_sensors(hass: HomeAssistant, person_entity_id: str) -> list[SensorEntity]:
    """Return the Therapy Hub sensors of one person."""
    return [
        BeurerPersonTherapySensor(hass, person_entity_id, description)
        for description in PERSON_SENSOR_DESCRIPTIONS
    ]


def _async_setup_hub_sensors(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the per-person sensors, also for persons created later."""
    known_persons = set(hass.states.async_entity_ids("person"))
    async_add_entities(
        [
            sensor
            for person_entity_id in sorted(known_persons)
            for sensor in _person_sensors(hass, person_entity_id)
        ]
    )

    @callback
    def _handle_new_person(event: Event[EventStateChangedData]) -> None:
        person_entity_id = event.data["entity_id"]
        if person_entity_id in known_persons:
            return
        known_persons.add(person_entity_id)
        async_add_entities(_person_sensors(hass, person_entity_id))

    entry.async_on_unload(
        async_track_state_added_domain(hass, "person", _handle_new_person)
    )


# Read-only, updated by the coordinator
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BeurerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the lamp's sensors, or the Therapy Hub's per-person sensors."""
    if is_hub_entry(entry):
        _async_setup_hub_sensors(hass, entry, async_add_entities)
        return
    coordinator = entry.runtime_data.coordinator
    name = entry.data.get("name", "Beurer Lamp")

    entities: list[SensorEntity] = [
        BeurerSensor(coordinator, name, description)
        for description in SENSOR_DESCRIPTIONS
    ]
    # Add therapy tracking sensors
    entities.extend(
        [
            BeurerTherapySensor(coordinator, name, description)
            for description in THERAPY_SENSOR_DESCRIPTIONS
        ]
    )
    # Add connection health sensors
    entities.extend(
        [
            BeurerConnectionHealthSensor(coordinator, name, description)
            for description in CONNECTION_HEALTH_SENSOR_DESCRIPTIONS
        ]
    )
    entities.append(
        BeurerSimulationProgressSensor(
            coordinator, name, SIMULATION_PROGRESS_DESCRIPTION
        )
    )
    async_add_entities(entities)


class BeurerSensor(CoordinatorEntity[BeurerDataUpdateCoordinator], SensorEntity):
    """Representation of a Beurer sensor."""

    _attr_has_entity_name = True

    # Prevent high-frequency diagnostic data from bloating the database
    # RSSI changes with every BLE advertisement (multiple times per second)
    _unrecorded_attributes = frozenset({"last_seen", "raw_value"})

    def __init__(
        self,
        coordinator: BeurerDataUpdateCoordinator,
        device_name: str,
        description: SensorEntityDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._instance = coordinator.instance
        self._device_name = device_name
        self.entity_description = description
        self._attr_unique_id = f"{format_mac(self._instance.mac)}_{description.key}"

    @property
    def native_value(self) -> int | str | datetime | None:
        """Return the sensor value."""
        if self.entity_description.key == "rssi":
            return self._instance.rssi
        if self.entity_description.key == "last_notification":
            return self._instance.last_raw_notification
        if self.entity_description.key == "last_time_sync":
            if self._instance.last_time_sync:
                return dt_util.utc_from_timestamp(self._instance.last_time_sync)
            return None
        return None

    @property
    def available(self) -> bool:
        """Return True if entity is available.

        Availability is based on connection state, not power state.
        """
        return self._instance.available

    @property
    def device_info(self) -> DeviceInfo:
        """Return device info."""
        mac = format_mac(self._instance.mac)
        return DeviceInfo(
            identifiers={(DOMAIN, mac)},
            name=self._device_name,
            manufacturer="Beurer",
            model=detect_model(self._device_name),
            sw_version=VERSION,
            connections={(CONNECTION_BLUETOOTH, mac)},
        )


class BeurerSimulationProgressSensor(BeurerSensor):
    """Progress of a running sunrise or sunset simulation (0 when idle)."""

    @property
    def native_value(self) -> int:
        """Return the progress in percent."""
        return self._instance.sunrise_simulation.progress_pct

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return which simulation runs: sunrise, sunset or none."""
        return {"simulation": self._instance.sunrise_simulation.kind or "none"}


class BeurerTherapySensor(CoordinatorEntity[BeurerDataUpdateCoordinator], SensorEntity):
    """Sensor for tracking light exposure.

    NOTE: This is a lifestyle/wellness feature for personal tracking.
    It is NOT a medical device and should not be used for medical purposes.
    """

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: BeurerDataUpdateCoordinator,
        device_name: str,
        description: SensorEntityDescription,
    ) -> None:
        """Initialize the therapy sensor."""
        super().__init__(coordinator)
        self._instance = coordinator.instance
        self._device_name = device_name
        self.entity_description = description
        self._attr_unique_id = f"{format_mac(self._instance.mac)}_{description.key}"

    @property
    def native_value(self) -> float | int | None:
        """Return the sensor value."""
        key = self.entity_description.key
        if key == "therapy_today":
            return round(self._instance.therapy_today_minutes, 1)
        if key == "therapy_week":
            return round(self._instance.therapy_week_minutes, 1)
        if key == "therapy_progress":
            return self._instance.therapy_goal_progress_pct
        return None

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return True  # Always available as tracking persists

    @property
    def device_info(self) -> DeviceInfo:
        """Return device info."""
        mac = format_mac(self._instance.mac)
        return DeviceInfo(
            identifiers={(DOMAIN, mac)},
            name=self._device_name,
            manufacturer="Beurer",
            model=detect_model(self._device_name),
            sw_version=VERSION,
            connections={(CONNECTION_BLUETOOTH, mac)},
        )


class BeurerConnectionHealthSensor(
    CoordinatorEntity[BeurerDataUpdateCoordinator], SensorEntity
):
    """Sensor for monitoring connection health metrics.

    Provides diagnostic information about BLE connection stability:
    - Reconnect count: Number of reconnections since startup
    - Command success rate: Percentage of successful BLE commands
    - Connection uptime: Seconds since current connection established
    """

    _attr_has_entity_name = True

    # Prevent high-frequency updates from bloating the database
    _unrecorded_attributes = frozenset({"total_commands"})

    def __init__(
        self,
        coordinator: BeurerDataUpdateCoordinator,
        device_name: str,
        description: SensorEntityDescription,
    ) -> None:
        """Initialize the connection health sensor."""
        super().__init__(coordinator)
        self._instance = coordinator.instance
        self._device_name = device_name
        self.entity_description = description
        self._attr_unique_id = f"{format_mac(self._instance.mac)}_{description.key}"

    @property
    def native_value(self) -> int | None:
        """Return the sensor value."""
        key = self.entity_description.key
        if key == "reconnect_count":
            return self._instance.reconnect_count
        if key == "command_success_rate":
            return self._instance.command_success_rate
        if key == "connection_uptime":
            return self._instance.connection_uptime_seconds
        return None

    @property
    def extra_state_attributes(self) -> dict[str, int] | None:
        """Return additional state attributes."""
        if self.entity_description.key == "command_success_rate":
            return {"total_commands": self._instance.total_commands}
        return None

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        # These metrics are always available (they track from startup)
        return True

    @property
    def device_info(self) -> DeviceInfo:
        """Return device info."""
        mac = format_mac(self._instance.mac)
        return DeviceInfo(
            identifiers={(DOMAIN, mac)},
            name=self._device_name,
            manufacturer="Beurer",
            model=detect_model(self._device_name),
            sw_version=VERSION,
            connections={(CONNECTION_BLUETOOTH, mac)},
        )


class BeurerPersonTherapySensor(SensorEntity):
    """Therapy of one Home Assistant person, summed over all lamps.

    Lives on the Therapy Hub device of the hub's own config entry.
    """

    _attr_has_entity_name = True
    _attr_should_poll = True

    def __init__(
        self,
        hass: HomeAssistant,
        person_entity_id: str,
        description: SensorEntityDescription,
    ) -> None:
        """Initialize the per-person sensor."""
        self.entity_description = description
        self._hass = hass
        self._person = person_entity_id
        slug = person_entity_id.split(".", 1)[1]
        # Unique ids of versions before 1.41, kept so history is not lost
        self._attr_unique_id = f"{description.key}_{slug}"
        person_state = hass.states.get(person_entity_id)
        self._attr_translation_placeholders = {
            "person": person_state.name if person_state else slug
        }
        self._attr_device_info = hub_device_info()

    @property
    def native_value(self) -> float | int:
        """Return the summed therapy value for this person."""
        key = self.entity_description.key
        if key == "therapy_today":
            return round(today_minutes_for(self._hass, self._person), 1)
        if key == "therapy_week":
            return round(week_minutes_for(self._hass, self._person), 1)
        return goal_progress_for(self._hass, self._person, self._first_goal())

    def _first_goal(self) -> int:
        """Return the daily goal from the first lamp's options."""
        for entry in lamp_entries(self._hass):
            return int(entry.options.get(CONF_THERAPY_GOAL, DEFAULT_THERAPY_GOAL))
        return DEFAULT_THERAPY_GOAL
