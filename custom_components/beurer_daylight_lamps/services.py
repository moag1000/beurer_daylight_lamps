"""Actions of the Beurer Daylight Lamps integration.

The lamp actions are entity actions of the light platform: Home Assistant
resolves the target (lamp, device, area, label), calls each lamp on its own
and reports a lamp whose command failed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import homeassistant.helpers.config_validation as cv
import probatio as vol
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import service
from homeassistant.util.color import color_temperature_to_rgb

from .const import DOMAIN, LOGGER, WHITE_MODE_THRESHOLD_KELVIN
from .therapy import SunriseProfile
from .wl90 import AlarmItem

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from homeassistant.helpers.typing import VolDictType

    from .beurer_daylight_lamps import BeurerInstance
    from .light import BeurerLight

SERVICE_APPLY_PRESET = "apply_preset"
SERVICE_SEND_RAW = "send_raw_command"
SERVICE_SET_ALARM = "set_alarm"
SERVICE_SET_THERAPY_USER = "set_therapy_user"
SERVICE_SET_TIMER = "set_timer"
SERVICE_START_SUNRISE = "start_sunrise"
SERVICE_START_SUNSET = "start_sunset"
SERVICE_STOP_SIMULATION = "stop_simulation"
SERVICE_SYNC_TIME = "sync_time"

ATTR_PRESET = "preset"
ATTR_COMMAND = "command"
ATTR_MINUTES = "minutes"
ATTR_DURATION = "duration"
ATTR_PROFILE = "profile"
ATTR_END_BRIGHTNESS = "end_brightness"
ATTR_SLOT = "slot"
ATTR_ENABLED = "enabled"
ATTR_HOUR = "hour"
ATTR_MINUTE = "minute"
ATTR_DAYS = "days"
ATTR_TONE = "tone"
ATTR_VOLUME = "volume"
ATTR_SNOOZE = "snooze"
ATTR_SUNRISE_ENABLED = "sunrise_enabled"
ATTR_SUNRISE_TIME = "sunrise_time"
ATTR_SUNRISE_BRIGHTNESS = "sunrise_brightness"

# brightness is 0-255; either rgb or color_temp_kelvin sets the color
PRESETS: dict[str, dict[str, Any]] = {
    "daylight_therapy": {"color_temp_kelvin": 5300, "brightness": 255},
    "relax": {"color_temp_kelvin": 2700, "brightness": 100},
    "focus": {"color_temp_kelvin": 5000, "brightness": 230},
    "reading": {"color_temp_kelvin": 4000, "brightness": 200},
    "warm_cozy": {"color_temp_kelvin": 2700, "brightness": 150},
    "cool_bright": {"color_temp_kelvin": 6500, "brightness": 255},
    "sunset": {"rgb": (255, 120, 50), "brightness": 180},
    "night_light": {"rgb": (255, 100, 50), "brightness": 30},
    "energize": {"color_temp_kelvin": 6000, "brightness": 255},
}

SUNRISE_PROFILES = [profile.value for profile in SunriseProfile]

DAY_BITS = {"Sun": 0, "Mon": 1, "Tue": 2, "Wed": 3, "Thu": 4, "Fri": 5, "Sat": 6}

PRESET_FIELDS: VolDictType = {vol.Required(ATTR_PRESET): vol.In(list(PRESETS))}
RAW_FIELDS: VolDictType = {vol.Required(ATTR_COMMAND): cv.string}
# The lamp's timer runs 1-120 minutes
TIMER_FIELDS: VolDictType = {
    vol.Required(ATTR_MINUTES): vol.All(vol.Coerce(int), vol.Range(min=1, max=120))
}
SUNRISE_FIELDS: VolDictType = {
    vol.Optional(ATTR_DURATION, default=15): vol.All(
        vol.Coerce(int), vol.Range(min=1, max=60)
    ),
    vol.Optional(ATTR_PROFILE, default="natural"): vol.In(SUNRISE_PROFILES),
}
SUNSET_FIELDS: VolDictType = {
    vol.Optional(ATTR_DURATION, default=30): vol.All(
        vol.Coerce(int), vol.Range(min=1, max=60)
    ),
    vol.Optional(ATTR_END_BRIGHTNESS, default=0): vol.All(
        vol.Coerce(int), vol.Range(min=0, max=100)
    ),
}
ALARM_FIELDS: VolDictType = {
    vol.Required(ATTR_SLOT): vol.All(vol.Coerce(int), vol.Range(min=0, max=2)),
    vol.Required(ATTR_ENABLED): cv.boolean,
    vol.Optional(ATTR_HOUR, default=7): vol.All(
        vol.Coerce(int), vol.Range(min=0, max=23)
    ),
    vol.Optional(ATTR_MINUTE, default=0): vol.All(
        vol.Coerce(int), vol.Range(min=0, max=59)
    ),
    vol.Optional(ATTR_DAYS, default="Mon,Tue,Wed,Thu,Fri"): cv.string,
    vol.Optional(ATTR_TONE, default=0): vol.All(
        vol.Coerce(int), vol.Range(min=0, max=11)
    ),
    vol.Optional(ATTR_VOLUME, default=5): vol.All(
        vol.Coerce(int), vol.Range(min=0, max=10)
    ),
    vol.Optional(ATTR_SNOOZE, default=10): vol.All(
        vol.Coerce(int), vol.In([1, 2, 5, 10, 20, 30])
    ),
    vol.Optional(ATTR_SUNRISE_ENABLED, default=True): cv.boolean,
    vol.Optional(ATTR_SUNRISE_TIME, default=20): vol.All(
        vol.Coerce(int), vol.Range(min=2, max=60)
    ),
    vol.Optional(ATTR_SUNRISE_BRIGHTNESS, default=50): vol.All(
        vol.Coerce(int), vol.Range(min=1, max=100)
    ),
}

SET_THERAPY_USER_SCHEMA = vol.Schema(
    {
        vol.Required("entity_id"): cv.entity_id,
        vol.Required("person"): cv.entity_id,
    }
)


def _instance(entity: BeurerLight) -> BeurerInstance:
    return entity.coordinator.instance


async def _async_apply_preset(entity: BeurerLight, call: ServiceCall) -> None:
    """Apply a preset like light.turn_on would."""
    preset = PRESETS[call.data[ATTR_PRESET]]
    instance = _instance(entity)
    brightness: int = preset["brightness"]
    if "rgb" in preset:
        await instance.set_color_with_brightness(preset["rgb"], brightness)
        return
    kelvin: int = preset["color_temp_kelvin"]
    if kelvin >= WHITE_MODE_THRESHOLD_KELVIN:
        # Daylight presets use the native white LEDs, like light.turn_on
        await instance.set_white(brightness)
        return
    red, green, blue = color_temperature_to_rgb(kelvin)
    await instance.set_color_with_brightness(
        (int(red), int(green), int(blue)), brightness
    )


async def _async_send_raw_command(entity: BeurerLight, call: ServiceCall) -> None:
    """Send raw bytes to the lamp (expert use)."""
    hex_str = call.data[ATTR_COMMAND].replace(" ", "").replace("0x", "")
    try:
        payload = [int(hex_str[i : i + 2], 16) for i in range(0, len(hex_str), 2)]
    except ValueError as err:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="invalid_hex_command",
            translation_placeholders={"command": call.data[ATTR_COMMAND]},
        ) from err
    await _instance(entity).send_command(payload)


async def _async_set_timer(entity: BeurerLight, call: ServiceCall) -> None:
    """Set the lamp's auto-off timer."""
    await _instance(entity).set_timer(call.data[ATTR_MINUTES])


async def _async_start_sunrise(entity: BeurerLight, call: ServiceCall) -> None:
    """Start a sunrise simulation (runs in the background)."""
    await _instance(entity).sunrise_simulation.start_sunrise(
        call.data[ATTR_DURATION], SunriseProfile(call.data[ATTR_PROFILE])
    )


async def _async_start_sunset(entity: BeurerLight, call: ServiceCall) -> None:
    """Start a sunset simulation (runs in the background)."""
    await _instance(entity).sunrise_simulation.start_sunset(
        call.data[ATTR_DURATION], call.data[ATTR_END_BRIGHTNESS]
    )


async def _async_stop_simulation(entity: BeurerLight, call: ServiceCall) -> None:
    """Stop a running sunrise or sunset."""
    await _instance(entity).sunrise_simulation.stop()


async def _async_sync_time(entity: BeurerLight, call: ServiceCall) -> None:
    """Set the lamp clock to Home Assistant's local time."""
    await _instance(entity).sync_time()


async def _async_set_alarm(entity: BeurerLight, call: ServiceCall) -> None:
    """Write one alarm slot of a WL wake-up light."""
    instance = _instance(entity)
    slot: int = call.data[ATTR_SLOT]
    if (controller := instance.wl90) is None or not instance.is_wl:
        LOGGER.warning("%s is not a wake-up light, alarm not set", instance.name)
        return
    if instance.is_wl75 and slot > 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="alarm_slot_not_available",
            translation_placeholders={"name": instance.name, "slot": str(slot)},
        )
    days = 0
    for day in filter(None, (d.strip() for d in call.data[ATTR_DAYS].split(","))):
        if (bit := DAY_BITS.get(day)) is None:
            # Silently dropping it would store an alarm on the wrong days
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_alarm_days",
                translation_placeholders={
                    "days": call.data[ATTR_DAYS],
                    "valid": ", ".join(DAY_BITS),
                },
            )
        days |= 1 << bit
    alarm = AlarmItem(
        slot=slot,
        enabled=call.data[ATTR_ENABLED],
        hour=call.data[ATTR_HOUR],
        minute=call.data[ATTR_MINUTE],
        days=days,
        tone=call.data[ATTR_TONE],
        volume=call.data[ATTR_VOLUME],
        snooze_minutes=call.data[ATTR_SNOOZE],
        sunrise_enabled=call.data[ATTR_SUNRISE_ENABLED],
        sunrise_time=call.data[ATTR_SUNRISE_TIME],
        sunrise_brightness=call.data[ATTR_SUNRISE_BRIGHTNESS],
    )
    await controller.sync_alarm(slot, alarm)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's actions."""
    actions: tuple[tuple[str, VolDictType, Callable[..., Awaitable[None]]], ...] = (
        (SERVICE_APPLY_PRESET, PRESET_FIELDS, _async_apply_preset),
        (SERVICE_SET_TIMER, TIMER_FIELDS, _async_set_timer),
        (SERVICE_START_SUNRISE, SUNRISE_FIELDS, _async_start_sunrise),
        (SERVICE_START_SUNSET, SUNSET_FIELDS, _async_start_sunset),
        (SERVICE_STOP_SIMULATION, {}, _async_stop_simulation),
        (SERVICE_SET_ALARM, ALARM_FIELDS, _async_set_alarm),
        (SERVICE_SYNC_TIME, {}, _async_sync_time),
    )
    for name, fields, func in actions:
        service.async_register_platform_entity_service(
            hass,
            DOMAIN,
            name,
            entity_domain=Platform.LIGHT,
            schema=fields,
            func=func,
        )
    # Arbitrary bytes can change any lamp setting: only for administrators
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SEND_RAW,
        admin_only=True,
        entity_domain=Platform.LIGHT,
        schema=RAW_FIELDS,
        func=_async_send_raw_command,
    )

    async def _async_set_therapy_user(call: ServiceCall) -> None:
        """Select the therapy user on the lamp of the given light entity."""
        light_entity_id: str = call.data["entity_id"]
        ent_reg = er.async_get(hass)
        light_entry = ent_reg.async_get(light_entity_id)
        if light_entry is None or light_entry.platform != DOMAIN:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="not_a_beurer_light",
                translation_placeholders={"entity_id": light_entity_id},
            )
        # The select's unique id is the light's unique id (the MAC) + suffix
        select_entity_id = ent_reg.async_get_entity_id(
            "select", DOMAIN, f"{light_entry.unique_id}_therapy_user"
        )
        if select_entity_id is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="therapy_user_select_missing",
                translation_placeholders={"entity_id": light_entity_id},
            )
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": select_entity_id, "option": call.data["person"]},
            blocking=True,
            context=call.context,
        )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_THERAPY_USER,
        _async_set_therapy_user,
        schema=SET_THERAPY_USER_SCHEMA,
    )
