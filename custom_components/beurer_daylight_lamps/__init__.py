"""The Beurer Daylight Lamps integration."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import homeassistant.helpers.config_validation as cv
from bleak.backends.device import BLEDevice
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.const import CONF_MAC, CONF_NAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store

from .beurer_daylight_lamps import BeurerInstance
from .config_flow import CONF_THERAPY_GOAL
from .const import DOMAIN, LOGGER
from .coordinator import BeurerDataUpdateCoordinator
from .data import BeurerConfigEntry, BeurerRuntimeData
from .services import async_setup_services
from .therapy_hub import HUB_DATA_KEY, get_or_create_hub

if TYPE_CHECKING:
    from homeassistant.helpers.typing import ConfigType

PLATFORMS: list[Platform] = [
    Platform.LIGHT,
    Platform.SENSOR,
    Platform.BUTTON,
    Platform.SELECT,
    Platform.NUMBER,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.MEDIA_PLAYER,
    Platform.EVENT,
    Platform.TIME,
]


def _get_ble_device_and_rssi(
    hass: HomeAssistant, mac_address: str
) -> tuple[Any | None, int | None]:
    """Get BLE device and RSSI for a MAC address.

    Tries both connectable and non-connectable device lookups to handle
    devices that alternate between advertisement types.

    Args:
        hass: Home Assistant instance
        mac_address: MAC address to look up

    Returns:
        Tuple of (BLEDevice or None, RSSI or None)
    """
    # Try connectable first, then non-connectable
    ble_device: BLEDevice | None = bluetooth.async_ble_device_from_address(
        hass, mac_address
    )
    if not ble_device:
        ble_device = bluetooth.async_ble_device_from_address(
            hass, mac_address, connectable=False
        )

    # Get RSSI from service info
    service_info = bluetooth.async_last_service_info(hass, mac_address)
    if not service_info:
        service_info = bluetooth.async_last_service_info(
            hass, mac_address, connectable=False
        )
    rssi = service_info.rssi if service_info else None

    return ble_device, rssi


def _get_or_create_ble_device(
    hass: HomeAssistant, mac_address: str, device_name: str
) -> tuple[Any, int | None, bool]:
    """Get existing BLE device or create a placeholder.

    Returns:
        Tuple of (BLEDevice, RSSI or None, device_initially_available)
    """
    ble_device, rssi = _get_ble_device_and_rssi(hass, mac_address)
    device_initially_available = ble_device is not None

    if ble_device is None:
        LOGGER.debug(
            "Device %s not currently visible via Bluetooth - will retry when seen",
            mac_address,
        )
        ble_device = BLEDevice(
            address=mac_address,
            name=device_name,
            details={},
        )
        LOGGER.info(
            "Created placeholder device for %s - waiting for Bluetooth advertisement",
            mac_address,
        )
    else:
        LOGGER.info(
            "Found device %s via HA Bluetooth stack (RSSI: %s)",
            mac_address,
            rssi,
        )

    return ble_device, rssi, device_initially_available


def _create_instance(
    hass: HomeAssistant,
    entry: BeurerConfigEntry,
    ble_device: Any,
    rssi: int | None,
    device_initially_available: bool,
) -> BeurerInstance:
    """Create a BeurerInstance, raising ConfigEntryNotReady on failure."""
    mac_address: str = entry.data[CONF_MAC]
    device_name: str = entry.data.get(CONF_NAME, "Beurer Lamp")

    try:
        instance = BeurerInstance(ble_device, rssi, hass)
        instance._entry = entry
        instance._device_name = device_name
        if not device_initially_available:
            instance._ble_available = False
            LOGGER.info("Device %s marked as initially unavailable", mac_address)
    except ValueError as err:
        LOGGER.error("Failed to create BeurerInstance for %s: %s", mac_address, err)
        ir.async_create_issue(
            hass,
            DOMAIN,
            f"initialization_failed_{entry.entry_id}",
            is_fixable=True,
            is_persistent=True,
            severity=ir.IssueSeverity.ERROR,
            translation_key="initialization_failed",
            translation_placeholders={
                "name": device_name,
                "mac": mac_address,
                "error": str(err),
            },
        )
        raise ConfigEntryNotReady(f"Failed to initialize {mac_address}") from err

    ir.async_delete_issue(hass, DOMAIN, f"initialization_failed_{entry.entry_id}")
    return instance


def _register_bluetooth_callbacks(
    hass: HomeAssistant,
    entry: BeurerConfigEntry,
    instance: BeurerInstance,
    mac_address: str,
) -> None:
    """Register Bluetooth discovery and unavailability callbacks."""

    @callback
    def _async_device_discovered(
        service_info: BluetoothServiceInfoBleak,
        change: BluetoothChange,
    ) -> None:
        """Handle Bluetooth advertisement from the device."""
        LOGGER.debug(
            "BLE advertisement from %s: RSSI=%s, change=%s, source=%s",
            service_info.address,
            service_info.rssi,
            change,
            service_info.source,
        )
        if service_info.rssi:
            instance.update_rssi(service_info.rssi)

        new_device, _ = _get_ble_device_and_rssi(hass, mac_address)
        if new_device:
            instance.update_ble_device(new_device)

        instance.mark_seen()

    entry.async_on_unload(
        bluetooth.async_register_callback(
            hass,
            _async_device_discovered,
            {"address": mac_address},
            BluetoothScanningMode.PASSIVE,
        )
    )
    LOGGER.debug("Registered Bluetooth callback for %s (passive scanning)", mac_address)

    @callback
    def _async_device_unavailable(
        service_info: BluetoothServiceInfoBleak,
    ) -> None:
        """Handle device becoming unavailable."""
        LOGGER.debug(
            "Device %s is no longer seen by any Bluetooth adapter",
            service_info.address,
        )
        instance.mark_unavailable()

    entry.async_on_unload(
        bluetooth.async_track_unavailable(
            hass,
            _async_device_unavailable,
            mac_address,
        )
    )
    LOGGER.debug("Registered unavailability tracker for %s", mac_address)


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration's actions (available even without a lamp)."""
    async_setup_services(hass)
    return True


THERAPY_STORAGE_VERSION = 1
THERAPY_SAVE_DELAY = 30  # seconds; pending saves are flushed when HA stops


def _therapy_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Return the store holding a lamp's therapy history and daily goal."""
    return Store(hass, THERAPY_STORAGE_VERSION, f"{DOMAIN}.therapy.{entry_id}")


async def _async_setup_therapy_storage(
    hass: HomeAssistant, entry: BeurerConfigEntry, instance: BeurerInstance
) -> Store[dict[str, Any]]:
    """Restore therapy minutes and goal, and save them again when they change."""
    store = _therapy_store(hass, entry.entry_id)
    tracker = instance.therapy_tracker
    if (data := await store.async_load()) is not None:
        tracker.load_storage_dict(data)
        LOGGER.debug(
            "Restored %d therapy sessions for %s", len(tracker.sessions), entry.title
        )
    elif (goal := entry.options.get(CONF_THERAPY_GOAL)) is not None:
        # First start: take the goal from the options
        tracker.daily_goal_minutes = int(goal)

    @callback
    def _schedule_save() -> None:
        store.async_delay_save(tracker.as_storage_dict, THERAPY_SAVE_DELAY)

    tracker.on_change = _schedule_save
    return store


async def _async_options_updated(hass: HomeAssistant, entry: BeurerConfigEntry) -> None:
    """Apply a changed daily goal from the options to the lamp."""
    if (goal := entry.options.get(CONF_THERAPY_GOAL)) is not None:
        instance = entry.runtime_data.instance
        if int(goal) != instance.therapy_daily_goal:
            instance.set_therapy_daily_goal(int(goal))


async def async_setup_entry(hass: HomeAssistant, entry: BeurerConfigEntry) -> bool:
    """Set up Beurer daylight lamp from a config entry."""
    mac_address = entry.data[CONF_MAC]
    device_name = entry.data.get(CONF_NAME, "Beurer Lamp")
    LOGGER.debug("Setting up Beurer device with MAC: %s", mac_address)

    ble_device, rssi, device_initially_available = _get_or_create_ble_device(
        hass, mac_address, device_name
    )

    LOGGER.debug("Device %s initial availability: %s", mac_address, rssi)

    ir.async_delete_issue(hass, DOMAIN, f"device_not_found_{entry.entry_id}")

    instance = _create_instance(
        hass,
        entry,
        ble_device,
        rssi,
        device_initially_available,
    )

    therapy_store = await _async_setup_therapy_storage(hass, entry, instance)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    coordinator = BeurerDataUpdateCoordinator(
        hass, instance, device_name, config_entry=entry
    )
    entry.runtime_data = BeurerRuntimeData(
        instance=instance, coordinator=coordinator, therapy_store=therapy_store
    )
    await coordinator.async_config_entry_first_refresh()

    _register_bluetooth_callbacks(hass, entry, instance, mac_address)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Ensure the virtual Therapy Hub device exists (singleton per hass instance).
    # ensure_device returns None when the entry is not yet registered (e.g. in
    # tests using bare MagicMock entries) — that is benign and we log nothing.
    hub = get_or_create_hub(hass)
    hub.ensure_device(entry)

    # Auto-connect after setup to get initial state (runs in background)
    async def _async_initial_connect() -> None:
        """Try to connect and get initial state."""
        if device_initially_available:
            await asyncio.sleep(2)
            LOGGER.debug("Attempting initial connection to %s", instance.name)
            # connect() logs a failure itself; it is retried on demand
            if await instance.connect():
                LOGGER.info("Initial connection to %s successful", instance.name)

    entry.async_create_background_task(
        hass,
        _async_initial_connect(),
        f"beurer_initial_connect_{mac_address}",
    )

    return True


async def async_unload_entry(hass: HomeAssistant, entry: BeurerConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        # Shutdown coordinator first
        await entry.runtime_data.coordinator.async_shutdown()
        # Then disconnect the BLE instance for good (no auto-reconnect: an
        # orphaned reconnect kept a proxy slot until HA restarted)
        await entry.runtime_data.instance.shutdown()
        # Save the therapy history now (a running session counts up to now)
        if (store := entry.runtime_data.therapy_store) is not None:
            await store.async_save(
                entry.runtime_data.instance.therapy_tracker.as_storage_dict()
            )

        # Remove the virtual Therapy Hub device only when the last entry is gone
        remaining = [
            e
            for e in hass.config_entries.async_entries(DOMAIN)
            if e.entry_id != entry.entry_id
        ]
        if not remaining:
            domain_data = hass.data.get(DOMAIN, {})
            hub = domain_data.get(HUB_DATA_KEY)
            if hub is not None:
                hub.remove_device()
                domain_data.pop(HUB_DATA_KEY, None)
            # Clear the sensors-added marker so re-adding the entry recreates
            # per-person sensors correctly.
            domain_data.pop(f"{HUB_DATA_KEY}_sensors_added", None)

    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: BeurerConfigEntry) -> None:
    """Delete the stored therapy history when the lamp is removed."""
    await _therapy_store(hass, entry.entry_id).async_remove()


async def async_remove_config_entry_device(
    hass: HomeAssistant,
    config_entry: BeurerConfigEntry,
    device_entry: dr.DeviceEntry,
) -> bool:
    """Remove a device from the config entry.

    This allows users to manually remove stale devices from the device registry.
    For single-device integrations like this one, the device is tied to the
    config entry, so we allow removal which effectively orphans the device
    until the config entry is also removed.

    Returns True to allow device removal, False to prevent it.
    """
    # For this integration, each config entry has exactly one device
    # We allow removal - the user can re-add via reconfiguration if needed
    LOGGER.info(
        "Allowing removal of device %s from config entry %s",
        device_entry.id,
        config_entry.entry_id,
    )
    return True
