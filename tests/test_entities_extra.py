"""Extra coverage for switch and sensor entities."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.beurer_daylight_lamps.exceptions import (
    BeurerError,
    BeurerWriteError,
)
from custom_components.beurer_daylight_lamps.sensor import (
    CONNECTION_HEALTH_SENSOR_DESCRIPTIONS,
    SENSOR_DESCRIPTIONS,
    THERAPY_SENSOR_DESCRIPTIONS,
    BeurerConnectionHealthSensor,
    BeurerSensor,
    BeurerTherapySensor,
)
from custom_components.beurer_daylight_lamps.switch import (
    DEVICE_SWITCH_DESCRIPTIONS,
    BeurerAlarmSwitch,
    BeurerDeviceSwitch,
)
from custom_components.beurer_daylight_lamps.wl90 import AlarmItem, WL90Controller


def _desc(descriptions, key):
    return next(d for d in descriptions if d.key == key)


@pytest.fixture
def coordinator() -> MagicMock:
    """Return a coordinator with a fake instance."""
    coord = MagicMock()
    inst = coord.instance
    inst.mac = "AA:BB:CC:DD:EE:FF"
    inst.available = True
    inst.set_feedback = AsyncMock()
    inst.set_fade = AsyncMock()
    inst.wl90 = MagicMock()
    inst.wl90.alarms = [AlarmItem(slot=0, hour=6, minute=5), AlarmItem(slot=1)]
    inst.wl90.sync_alarm = AsyncMock()
    return coord


class TestDeviceSwitch:
    """Feedback sound and fade switches."""

    async def test_feedback(self, coordinator: MagicMock) -> None:
        sw = BeurerDeviceSwitch(
            coordinator, "TL100", _desc(DEVICE_SWITCH_DESCRIPTIONS, "feedback_sound")
        )
        coordinator.instance.feedback_enabled = True
        assert sw.is_on is True
        assert sw.available
        assert sw.unique_id == "aa:bb:cc:dd:ee:ff_feedback_sound"
        assert sw.device_info["manufacturer"] == "Beurer"
        await sw.async_turn_on()
        coordinator.instance.set_feedback.assert_awaited_with(True)  # noqa: FBT003
        await sw.async_turn_off()
        coordinator.instance.set_feedback.assert_awaited_with(False)  # noqa: FBT003
        coordinator.instance.set_fade.assert_not_awaited()

    async def test_fade(self, coordinator: MagicMock) -> None:
        sw = BeurerDeviceSwitch(
            coordinator, "TL100", _desc(DEVICE_SWITCH_DESCRIPTIONS, "fade")
        )
        coordinator.instance.fade_enabled = False
        assert sw.is_on is False
        await sw.async_turn_on()
        coordinator.instance.set_fade.assert_awaited_with(True)  # noqa: FBT003
        await sw.async_turn_off()
        coordinator.instance.set_fade.assert_awaited_with(False)  # noqa: FBT003

    async def test_unknown_key(self, coordinator: MagicMock) -> None:
        desc = MagicMock()
        desc.key = "other"
        sw = BeurerDeviceSwitch(coordinator, "TL100", desc)
        assert sw.is_on is None
        await sw.async_turn_on()
        await sw.async_turn_off()
        coordinator.instance.set_feedback.assert_not_awaited()
        coordinator.instance.set_fade.assert_not_awaited()


class TestAlarmSwitch:
    """Alarm slot switches."""

    async def test_toggle(self, coordinator: MagicMock) -> None:
        inst = coordinator.instance
        inst.is_wl75 = False
        inst.send_command = AsyncMock()
        inst.wl90 = WL90Controller(inst)
        inst.wl90.alarms[0] = AlarmItem(slot=0, hour=6, minute=5)
        sw = BeurerAlarmSwitch(coordinator, "WL90", 0)
        sw.async_write_ha_state = MagicMock()
        assert sw.unique_id == "aa:bb:cc:dd:ee:ff_alarm_1"
        assert sw.available
        assert not sw.is_on
        await sw.async_turn_on()
        assert sw.is_on
        await sw.async_turn_off()
        assert not sw.is_on
        assert sw.async_write_ha_state.call_count == 2
        attrs = sw.extra_state_attributes
        assert attrs["time"] == "06:05"
        assert attrs["slot"] == 0
        assert attrs["days"] == ["Mon", "Tue", "Wed", "Thu", "Fri"]
        assert sw.device_info["name"] == "WL90"

    async def test_lost_command_keeps_alarm_state(self, coordinator: MagicMock) -> None:
        """The switch must not show an alarm the lamp never received."""
        inst = coordinator.instance
        inst.is_wl75 = False
        inst.send_command = AsyncMock(side_effect=BeurerWriteError("WL90"))
        inst.wl90 = WL90Controller(inst)
        sw = BeurerAlarmSwitch(coordinator, "WL90", 0)
        sw.async_write_ha_state = MagicMock()
        with pytest.raises(BeurerError):
            await sw.async_turn_on()
        assert not sw.is_on
        assert not inst.wl90.alarms[0].enabled

    async def test_missing_slot(self, coordinator: MagicMock) -> None:
        sw = BeurerAlarmSwitch(coordinator, "WL75", 2)
        assert not sw.available
        assert not sw.is_on
        assert sw.extra_state_attributes == {}
        await sw.async_turn_on()
        await sw.async_turn_off()
        coordinator.instance.wl90.sync_alarm.assert_not_awaited()

    async def test_no_controller(self, coordinator: MagicMock) -> None:
        coordinator.instance.wl90 = None
        sw = BeurerAlarmSwitch(coordinator, "TL100", 0)
        assert not sw.available
        await sw.async_turn_on()


class TestSensors:
    """Diagnostic, therapy and health sensors."""

    def test_last_time_sync(self, coordinator: MagicMock) -> None:
        sensor = BeurerSensor(
            coordinator, "WL90", _desc(SENSOR_DESCRIPTIONS, "last_time_sync")
        )
        coordinator.instance.last_time_sync = 0
        assert sensor.native_value is None
        coordinator.instance.last_time_sync = 1_700_000_000
        assert isinstance(sensor.native_value, datetime)

    def test_unknown_keys(self, coordinator: MagicMock) -> None:
        desc = MagicMock()
        desc.key = "other"
        assert BeurerSensor(coordinator, "x", desc).native_value is None
        assert BeurerTherapySensor(coordinator, "x", desc).native_value is None
        health = BeurerConnectionHealthSensor(coordinator, "x", desc)
        assert health.native_value is None
        assert health.extra_state_attributes is None

    def test_therapy_device_info(self, coordinator: MagicMock) -> None:
        sensor = BeurerTherapySensor(
            coordinator, "TL100", _desc(THERAPY_SENSOR_DESCRIPTIONS, "therapy_today")
        )
        assert sensor.available
        assert sensor.device_info["name"] == "TL100"

    def test_health(self, coordinator: MagicMock) -> None:
        inst = coordinator.instance
        inst.reconnect_count = 3
        inst.command_success_rate = 97
        inst.connection_uptime_seconds = 120
        inst.total_commands = 40
        values = {}
        for desc in CONNECTION_HEALTH_SENSOR_DESCRIPTIONS:
            sensor = BeurerConnectionHealthSensor(coordinator, "TL100", desc)
            values[desc.key] = sensor.native_value
            assert sensor.available
            assert sensor.device_info["manufacturer"] == "Beurer"
        assert values == {
            "reconnect_count": 3,
            "command_success_rate": 97,
            "connection_uptime": 120,
        }
        rate = BeurerConnectionHealthSensor(
            coordinator,
            "TL100",
            _desc(CONNECTION_HEALTH_SENSOR_DESCRIPTIONS, "command_success_rate"),
        )
        assert rate.extra_state_attributes == {"total_commands": 40}
