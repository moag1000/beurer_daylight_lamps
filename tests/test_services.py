"""Actions through Home Assistant's real service and target handling.

The lamps are set up through the real integration (see ``setup_lamp``):
schema validation, target resolution (entity, device, area) and the entity
action dispatch all run as in Home Assistant. Only the lamp's command
methods are replaced, to see what would be sent over Bluetooth.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import format_mac
from pytest_homeassistant_custom_component.common import MockUser

from custom_components.beurer_daylight_lamps.const import DOMAIN
from custom_components.beurer_daylight_lamps.exceptions import BeurerWriteError
from custom_components.beurer_daylight_lamps.therapy import SunriseProfile

MAC = "AA:BB:CC:DD:EE:01"
MAC_2 = "AA:BB:CC:DD:EE:02"
LIGHT = "light.tl100"
LIGHT_2 = "light.tl100_2"


async def _regular_user(hass: HomeAssistant) -> MockUser:
    """Return a user who may control all entities but is no administrator."""
    users_group = await hass.auth.async_get_group(GROUP_ID_USER)
    return MockUser(groups=[users_group]).add_to_hass(hass)


def _lamp(entry):
    return entry.runtime_data.instance


# Every lamp action with minimal valid data and the lamp method it reaches
LAMP_ACTIONS = [
    ("apply_preset", {"preset": "relax"}, "set_color_with_brightness"),
    ("send_raw_command", {"command": "33 01 1E"}, "send_command"),
    ("set_timer", {"minutes": 1}, "set_timer"),
    ("start_sunrise", {}, "sunrise_simulation.start_sunrise"),
    ("start_sunset", {}, "sunrise_simulation.start_sunset"),
    ("stop_simulation", {}, "sunrise_simulation.stop"),
    ("sync_time", {}, "sync_time"),
]


def _patch_method(lamp, path: str, mock: AsyncMock):
    owner = lamp
    *parents, name = path.split(".")
    for parent in parents:
        owner = getattr(owner, parent)
    return patch.object(owner, name, mock)


@pytest.mark.parametrize(("action", "data", "method"), LAMP_ACTIONS)
async def test_action_reaches_targeted_lamp(
    hass: HomeAssistant, setup_lamp, action: str, data: dict, method: str
) -> None:
    """Each action with a light target reaches that lamp, and only that one."""
    lamp = _lamp(await setup_lamp(MAC))
    other = _lamp(await setup_lamp(MAC_2))
    mock, other_mock = AsyncMock(), AsyncMock()
    with _patch_method(lamp, method, mock), _patch_method(other, method, other_mock):
        await hass.services.async_call(
            DOMAIN, action, dict(data), target={"entity_id": LIGHT}, blocking=True
        )
    mock.assert_awaited_once()
    other_mock.assert_not_awaited()


@pytest.mark.parametrize("target_kind", ["device_id", "area_id"])
async def test_device_or_area_target_reaches_lamp_once(
    hass: HomeAssistant, setup_lamp, target_kind: str
) -> None:
    """A device or area target (as picked in the UI) reaches the lamp once."""
    lamp = _lamp(await setup_lamp(MAC))
    dev_reg = dr.async_get(hass)
    device = next(
        d for d in dev_reg.devices if (DOMAIN, format_mac(MAC)) in d.identifiers
    )
    area = ar.async_get(hass).async_create("Bedroom")
    dev_reg.async_update_device(device.id, area_id=area.id)
    target = device.id if target_kind == "device_id" else area.id

    with patch.object(lamp, "set_timer", AsyncMock()) as set_timer:
        await hass.services.async_call(
            DOMAIN,
            "set_timer",
            {"minutes": 1},
            target={target_kind: target},
            blocking=True,
        )
    set_timer.assert_awaited_once_with(1)


async def test_failing_lamp_does_not_stop_the_others(
    hass: HomeAssistant, setup_lamp
) -> None:
    """One lamp out of reach: the other still gets the command, the call fails."""
    lamp = _lamp(await setup_lamp(MAC))
    other = _lamp(await setup_lamp(MAC_2))
    failing = AsyncMock(side_effect=BeurerWriteError(lamp.name))
    with (
        patch.object(lamp.sunrise_simulation, "start_sunrise", failing),
        patch.object(other.sunrise_simulation, "start_sunrise", AsyncMock()) as ok,
        pytest.raises(HomeAssistantError),
    ):
        await hass.services.async_call(
            DOMAIN,
            "start_sunrise",
            {"duration": 20, "profile": "gentle"},
            target={"entity_id": [LIGHT, LIGHT_2]},
            blocking=True,
        )
    ok.assert_awaited_once_with(20, SunriseProfile.GENTLE)


async def test_unavailable_lamp_is_skipped(hass: HomeAssistant, setup_lamp) -> None:
    """A lamp no adapter sees is skipped like any unavailable entity in HA."""
    lamp = _lamp(await setup_lamp(MAC))
    lamp.mark_unavailable()
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == "unavailable"
    with patch.object(lamp, "set_timer", AsyncMock()) as set_timer:
        await hass.services.async_call(
            DOMAIN,
            "set_timer",
            {"minutes": 5},
            target={"entity_id": LIGHT},
            blocking=True,
        )
    set_timer.assert_not_awaited()


@pytest.mark.parametrize(
    ("preset", "method", "args"),
    [
        # Daylight uses the native white LEDs, like light.turn_on
        ("daylight_therapy", "set_white", (255,)),
        # Warm white is mixed from RGB
        ("relax", "set_color_with_brightness", ((255, 166, 87), 100)),
        ("night_light", "set_color_with_brightness", ((255, 100, 50), 30)),
    ],
)
async def test_apply_preset(
    hass: HomeAssistant, setup_lamp, preset: str, method: str, args: tuple
) -> None:
    """A preset sends the same commands as the matching light.turn_on."""
    lamp = _lamp(await setup_lamp(MAC))
    with patch.object(lamp, method, AsyncMock()) as mock:
        await hass.services.async_call(
            DOMAIN,
            "apply_preset",
            {"preset": preset},
            target={"entity_id": LIGHT},
            blocking=True,
        )
    mock.assert_awaited_once_with(*args)


@pytest.mark.parametrize(
    ("command", "payload"),
    [("33 01 1E", [0x33, 0x01, 0x1E]), ("0x33 0x01 0x1E", [0x33, 0x01, 0x1E])],
)
async def test_raw_command_bytes(
    hass: HomeAssistant, setup_lamp, command: str, payload: list[int]
) -> None:
    """The raw command reaches the lamp as bytes."""
    lamp = _lamp(await setup_lamp(MAC))
    with patch.object(lamp, "send_command", AsyncMock()) as send:
        await hass.services.async_call(
            DOMAIN,
            "send_raw_command",
            {"command": command},
            target={"entity_id": LIGHT},
            blocking=True,
        )
    send.assert_awaited_once_with(payload)


async def test_raw_command_invalid_hex(hass: HomeAssistant, setup_lamp) -> None:
    """Invalid hex is rejected with a translated error and nothing is sent."""
    lamp = _lamp(await setup_lamp(MAC))
    with (
        patch.object(lamp, "send_command", AsyncMock()) as send,
        pytest.raises(ServiceValidationError) as err,
    ):
        await hass.services.async_call(
            DOMAIN,
            "send_raw_command",
            {"command": "ZZ"},
            target={"entity_id": LIGHT},
            blocking=True,
        )
    assert err.value.translation_key == "invalid_hex_command"
    send.assert_not_awaited()


async def test_raw_command_needs_admin(hass: HomeAssistant, setup_lamp) -> None:
    """A non-admin user cannot send raw bytes; nothing reaches the lamp."""
    lamp = _lamp(await setup_lamp(MAC))
    user = await _regular_user(hass)
    with (
        patch.object(lamp, "send_command", AsyncMock()) as send,
        pytest.raises(Unauthorized),
    ):
        await hass.services.async_call(
            DOMAIN,
            "send_raw_command",
            {"command": "33 01 1E"},
            target={"entity_id": LIGHT},
            blocking=True,
            context=Context(user_id=user.id),
        )
    send.assert_not_awaited()


async def test_regular_user_controls_lamp(hass: HomeAssistant, setup_lamp) -> None:
    """The other lamp actions stay available to regular users."""
    lamp = _lamp(await setup_lamp(MAC))
    user = await _regular_user(hass)
    with patch.object(lamp, "set_timer", AsyncMock()) as set_timer:
        await hass.services.async_call(
            DOMAIN,
            "set_timer",
            {"minutes": 5},
            target={"entity_id": LIGHT},
            blocking=True,
            context=Context(user_id=user.id),
        )
    set_timer.assert_awaited_once_with(5)


async def test_set_alarm_on_wake_up_light(hass: HomeAssistant, setup_lamp) -> None:
    """The alarm reaches a WL90 with the days as bit mask."""
    lamp = _lamp(await setup_lamp(MAC, "WL90"))
    assert lamp.wl90 is not None
    with patch.object(lamp.wl90, "sync_alarm", AsyncMock()) as sync_alarm:
        await hass.services.async_call(
            DOMAIN,
            "set_alarm",
            {"slot": 1, "enabled": True, "hour": 6, "minute": 30, "days": "Mon, Sun"},
            target={"entity_id": "light.wl90"},
            blocking=True,
        )
    slot, alarm = sync_alarm.await_args.args
    assert slot == 1
    assert (alarm.hour, alarm.minute, alarm.days) == (6, 30, 0b11)


async def test_set_alarm_rejects_unknown_day(hass: HomeAssistant, setup_lamp) -> None:
    """An unknown day name fails instead of storing the alarm on fewer days."""
    lamp = _lamp(await setup_lamp(MAC, "WL90"))
    with (
        patch.object(lamp.wl90, "sync_alarm", AsyncMock()) as sync_alarm,
        pytest.raises(ServiceValidationError) as err,
    ):
        await hass.services.async_call(
            DOMAIN,
            "set_alarm",
            {"slot": 0, "enabled": True, "days": "Mo,Di"},
            target={"entity_id": "light.wl90"},
            blocking=True,
        )
    assert err.value.translation_key == "invalid_alarm_days"
    sync_alarm.assert_not_awaited()


async def test_set_alarm_rejects_wl75_slot_2(hass: HomeAssistant, setup_lamp) -> None:
    """The WL75 has two alarms: slot 2 fails instead of reporting success."""
    lamp = _lamp(await setup_lamp(MAC, "WL75"))
    with (
        patch.object(lamp.wl90, "sync_alarm", AsyncMock()) as sync_alarm,
        pytest.raises(ServiceValidationError) as err,
    ):
        await hass.services.async_call(
            DOMAIN,
            "set_alarm",
            {"slot": 2, "enabled": True},
            target={"entity_id": "light.wl75"},
            blocking=True,
        )
    assert err.value.translation_key == "alarm_slot_not_available"
    sync_alarm.assert_not_awaited()


async def test_set_alarm_skips_daylight_lamp(hass: HomeAssistant, setup_lamp) -> None:
    """A daylight lamp in the target (e.g. same area) has no alarm: no error."""
    lamp = _lamp(await setup_lamp(MAC))
    assert lamp.wl90 is None
    await hass.services.async_call(
        DOMAIN,
        "set_alarm",
        {"slot": 0, "enabled": True},
        target={"entity_id": LIGHT},
        blocking=True,
    )


async def test_set_therapy_user(hass: HomeAssistant, setup_lamp) -> None:
    """The therapy user is selected on the lamp's select entity."""
    hass.states.async_set("person.anna", "home")
    await setup_lamp(MAC)
    await hass.services.async_call(
        DOMAIN,
        "set_therapy_user",
        {"entity_id": LIGHT, "person": "person.anna"},
        blocking=True,
    )
    assert hass.states.get("select.tl100_therapy_user").state == "person.anna"


async def test_set_therapy_user_rejects_other_light(
    hass: HomeAssistant, setup_lamp
) -> None:
    """A light of another integration gives a translated error."""
    await setup_lamp(MAC)
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            "set_therapy_user",
            {"entity_id": "light.kitchen", "person": "person.anna"},
            blocking=True,
        )
    assert err.value.translation_key == "not_a_beurer_light"
