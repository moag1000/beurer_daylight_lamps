"""Fixtures for Beurer Daylight Lamps tests."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from bluetooth_data_tools import monotonic_time_coarse
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_get_advertisement_callback,
)
from homeassistant.const import CONF_MAC, CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import format_mac
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.beurer_daylight_lamps.beurer_daylight_lamps import (
    BeurerInstance,
)
from custom_components.beurer_daylight_lamps.const import DOMAIN


@dataclass
class MockRuntimeData:
    """Mock runtime data matching BeurerRuntimeData structure.

    This mirrors the BeurerRuntimeData dataclass from __init__.py
    for use in tests without importing the actual integration.
    """

    instance: MagicMock
    coordinator: MagicMock = None

    def __post_init__(self):
        if self.coordinator is None:
            self.coordinator = MagicMock()
            # Ensure coordinator.instance points to the same instance
            self.coordinator.instance = self.instance


def create_mock_coordinator(instance: MagicMock) -> MagicMock:
    """Create a mock coordinator with the given instance."""
    coordinator = MagicMock()
    coordinator.instance = instance
    coordinator.data = {
        "is_on": instance.is_on if hasattr(instance, "is_on") else True,
        "available": instance.available if hasattr(instance, "available") else True,
    }
    return coordinator


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable custom integrations for all tests."""
    return


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Mock setting up a config entry."""
    with patch(
        "custom_components.beurer_daylight_lamps.async_setup_entry",
        return_value=True,
    ) as mock_setup:
        yield mock_setup


@pytest.fixture
def mock_config_entry_data() -> dict:
    """Return mock config entry data."""
    return {
        CONF_MAC: "AA:BB:CC:DD:EE:FF",
        CONF_NAME: "Test TL100",
    }


@pytest.fixture
def mock_ble_device() -> MagicMock:
    """Create a mock BLE device."""
    device = MagicMock()
    device.address = "AA:BB:CC:DD:EE:FF"
    device.name = "TL100"
    return device


@pytest.fixture
def mock_beurer_instance() -> Generator[MagicMock]:
    """Create a mock BeurerInstance."""
    with patch("custom_components.beurer_daylight_lamps.BeurerInstance") as mock_class:
        instance = MagicMock()
        instance.last_time_sync = None
        instance.mac = "AA:BB:CC:DD:EE:FF"
        instance.is_on = True
        instance.rgb_color = (255, 255, 255)
        instance.color_brightness = 255
        instance.white_brightness = 255
        instance.effect = "Off"
        instance.color_mode = "white"
        instance.rssi = -60
        instance.available = True
        instance.is_connected = True
        instance.ble_available = True
        instance.supported_effects = [
            "Off",
            "Random",
            "Rainbow",
            "Rainbow Slow",
            "Fusion",
            "Pulse",
            "Wave",
            "Chill",
            "Action",
            "Forest",
            "Summer",
        ]
        instance.update = AsyncMock()
        instance.turn_on = AsyncMock()
        instance.turn_off = AsyncMock()
        instance.set_color = AsyncMock()
        instance.set_white = AsyncMock()
        instance.set_effect = AsyncMock()
        instance.set_color_brightness = AsyncMock()
        instance.connect = AsyncMock(return_value=True)
        instance.disconnect = AsyncMock()
        instance.set_update_callback = MagicMock()
        instance.remove_update_callback = MagicMock()
        instance.update_rssi = MagicMock()
        mock_class.return_value = instance
        yield instance


@pytest.fixture
def mock_discover() -> Generator[AsyncMock]:
    """Mock BLE discovery."""
    with patch(
        "custom_components.beurer_daylight_lamps.beurer_daylight_lamps.discover"
    ) as mock:
        mock.return_value = []
        yield mock


@pytest.fixture
def mock_get_device() -> Generator[AsyncMock]:
    """Mock get_device function."""
    with patch("custom_components.beurer_daylight_lamps.get_device") as mock:
        device = MagicMock()
        device.address = "AA:BB:CC:DD:EE:FF"
        device.name = "TL100"
        mock.return_value = (device, -60)  # Returns tuple (device, rssi)
        yield mock


@pytest.fixture
async def bluetooth_ready(hass: HomeAssistant, mock_bluetooth: None) -> None:
    """Set up Home Assistant's Bluetooth stack without real adapters."""
    assert await async_setup_component(hass, "bluetooth", {})
    await hass.async_block_till_done()


@pytest.fixture
async def setup_lamp(
    hass: HomeAssistant, bluetooth_ready: None
) -> AsyncGenerator[Callable[..., Awaitable[MockConfigEntry]]]:
    """Return a factory that sets up a lamp through the real integration.

    Everything runs as in Home Assistant (config entry setup, platforms,
    entity and device registries, Bluetooth callbacks) except the GATT
    connection: the lamp advertises, but connecting fails. Tests patch the
    instance's command methods to see what reaches the lamp.
    """

    async def _setup(
        mac: str, name: str = "TL100", entry: MockConfigEntry | None = None
    ) -> MockConfigEntry:
        advertise(hass, mac, name)
        if entry is None:
            entry = MockConfigEntry(
                domain=DOMAIN,
                data={CONF_MAC: mac, CONF_NAME: name},
                unique_id=format_mac(mac),
                title=name,
            )
            entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry

    with patch.object(BeurerInstance, "connect", AsyncMock(return_value=False)):
        yield _setup
        for entry in hass.config_entries.async_entries(DOMAIN):
            await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


def lamp_service_info(mac: str, name: str) -> BluetoothServiceInfoBleak:
    """Return a connectable advertisement of a lamp, as a local adapter hears it."""
    advertisement = AdvertisementData(
        local_name=name,
        manufacturer_data={},
        service_data={},
        service_uuids=[],
        tx_power=-127,
        rssi=-60,
        platform_data=(),
    )
    return BluetoothServiceInfoBleak(
        name=name,
        address=mac,
        rssi=-60,
        manufacturer_data={},
        service_data={},
        service_uuids=[],
        source="local",
        device=BLEDevice(mac, name, {}),
        advertisement=advertisement,
        connectable=True,
        time=monotonic_time_coarse(),
        tx_power=-127,
    )


def advertise(hass: HomeAssistant, mac: str, name: str) -> None:
    """Feed one advertisement of the lamp into Home Assistant's Bluetooth stack."""
    async_get_advertisement_callback(hass)(lamp_service_info(mac, name))
