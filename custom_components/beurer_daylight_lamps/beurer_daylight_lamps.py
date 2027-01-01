"""Beurer Daylight Lamp BLE communication module.

This module handles BLE communication with Beurer TL50/TL70/TL80/TL90/TL100 daylight lamps.

Protocol Overview:
- Commands are sent as packets with header, length, payload, checksum, and trailer
- Packet structure: [0xFE, 0xEF, 0x0A, length, 0xAB, 0xAA, payload_len, ...payload..., checksum, 0x55, 0x0D, 0x0A]

Command bytes (first byte of payload):
- 0x30: Request status
- 0x31: Set brightness (0-100%)
- 0x32: Set RGB color
- 0x34: Set effect
- 0x35: Turn off
- 0x37: Set mode (white=0x01, rgb=0x02)

Notification versions (byte 8 of response):
- 1: White mode status
- 2: RGB mode status
- 255: Device off
- 0: Device shutdown
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import time
from typing import TYPE_CHECKING, Any

from bleak import BleakClient  # noqa: TC002 - needed at runtime for test mocking
from bleak.exc import BleakError
from bleak_retry_connector import (
    BleakAbortedError,
    BleakClientWithServiceCache,
    BleakConnectionError,
    BleakNotFoundError,
    BleakOutOfConnectionSlotsError,
    establish_connection,
)
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import BluetoothReachabilityIntent
from homeassistant.components.light import ColorMode  # type: ignore[attr-defined]
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import format_mac
from homeassistant.util import dt as dt_util

from .exceptions import (
    BeurerConnectionError,
    BeurerError,
    BeurerNotSupportedError,
    BeurerSettingsUnknownError,
    BeurerWriteError,
)
from .signal_health import PROBLEM_WEAK_SIGNAL, SignalHealthMonitor
from .therapy import (
    SimulationSettings,
    SunriseSimulation,
    TherapySession,
    TherapyTracker,
)
from .wl75 import WL75Controller
from .wl90 import WL90Controller

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

    from bleak.backends.characteristic import BleakGATTCharacteristic
    from bleak.backends.device import BLEDevice
    from homeassistant.core import HomeAssistant

from .const import (
    # Adapter failure constants
    BUTTON_EVENT_DEDUPE_WINDOW,
    CMD_ALARM_SYNC,
    CMD_BRIGHTNESS,
    CMD_COLOR,
    # Protocol commands
    CMD_DEVICE_PERMISSION,
    CMD_EFFECT,
    CMD_MODE,
    CMD_MUSIC_QUERY,
    CMD_OFF,
    CMD_RADIO_SYNC_STATUS,
    CMD_SETTINGS_READ,
    CMD_SETTINGS_WRITE,
    CMD_STATUS,
    # APK-discovered commands
    CMD_TIME_SYNC,
    CMD_TIMER_CANCEL,
    CMD_TIMER_TOGGLE,
    CMD_TIMER_VALUE,
    # WL75 protocol commands
    CMD_WL75_ALARM_READ,
    CMD_WL75_LIGHT_BRIGHTNESS,
    CMD_WL75_LIGHT_STATUS,
    CMD_WL75_LIGHT_SWITCH,
    CMD_WL75_LIGHT_TIMER_SWITCH,
    CMD_WL75_LIGHT_TIMER_VALUE,
    CMD_WL75_MOODLIGHT_BRIGHTNESS,
    CMD_WL75_MOODLIGHT_COLOR,
    CMD_WL75_MOODLIGHT_SCENE,
    CMD_WL75_MOODLIGHT_STATUS,
    CMD_WL75_MOODLIGHT_SWITCH,
    CMD_WL75_MOODLIGHT_TIMER_SWITCH,
    CMD_WL75_MOODLIGHT_TIMER_VALUE,
    CMD_WL75_PERMISSION,
    CMD_WL75_SETTINGS_READ,
    CMD_WL75_SETTINGS_WRITE,
    CMD_WL75_TIME_SYNC,
    # Timing constants
    COMMAND_DELAY,
    COMMAND_TIMEOUT,
    CONNECTION_STALE_TIMEOUT,
    # Connection health constants
    CONNECTION_WATCHDOG_INTERVAL,
    DOMAIN,
    EFFECT_DELAY,
    EVENT_THERAPY_SESSION,
    EVENT_TYPE_SLEEP_TIMER_FINISHED,
    EVENT_TYPE_THERAPY_SESSION_FINISHED,
    EVENT_TYPE_TIMER_CANCELLED,
    EVENT_TYPE_TIMER_FINISHED,
    IDLE_DISCONNECT_DELAY,
    LOGGER,
    MAX_UNANSWERED_STATUS_REQUESTS,
    MIN_COMMAND_INTERVAL,
    MODE_CHANGE_DELAY,
    MODE_RGB,
    MODE_SWITCH_SETTLE_DELAY,
    MODE_WHITE,
    NATIVE_WHITE_KELVIN,
    OFF_REPLIES_REQUIRED,
    POST_CONNECT_SETTLE,
    READ_CHARACTERISTIC_UUID,
    RECONNECT_BACKOFF_MULTIPLIER,
    # Reconnection constants
    RECONNECT_INITIAL_BACKOFF,
    RECONNECT_MAX_BACKOFF,
    RECONNECT_MIN_INTERVAL,
    # Response command bytes
    RESP_DEVICE_PERMISSION,
    RESP_LIGHT_TIMER_END,
    RESP_MOONLIGHT_TIMER_END,
    RESP_POWER_BUTTON,
    RESP_SETTINGS_FROM_DEVICE,
    RESP_SETTINGS_SYNC,
    RESP_STATUS,
    # WL75 response command bytes
    RESP_WL75_LIGHT_BRIGHTNESS,
    RESP_WL75_LIGHT_STATUS,
    RESP_WL75_LIGHT_SWITCH,
    RESP_WL75_MOODLIGHT_BRIGHTNESS,
    RESP_WL75_MOODLIGHT_COLOR,
    RESP_WL75_MOODLIGHT_SCENE,
    RESP_WL75_MOODLIGHT_STATUS,
    RESP_WL75_MOODLIGHT_SWITCH,
    RESP_WL75_PERMISSION,
    RESP_WL75_SETTINGS,
    RESP_WL75_TIMER_END,
    RESP_WL75_UPDATE_SETTINGS,
    RESP_WL75_UPDATE_TIME,
    STATE_HOLD_SECONDS,
    STATUS_DELAY,
    SUPPORTED_EFFECTS,
    THERAPY_MIN_BRIGHTNESS,
    THERAPY_RESUME_WINDOW,
    THERAPY_SESSION_CHECK_SECONDS,
    THERAPY_USER_UNKNOWN,
    TURN_OFF_DELAY,
    WRITE_CHARACTERISTIC_UUID,
    is_wl75_model,
    is_wl90_model,
    is_wl_model,
)


class _TaskLock:
    """asyncio.Lock that the task holding it may enter again.

    Commands call each other (turn_on -> set_effect) and connect() can be
    reached again from its own setup, so a plain Lock would deadlock.
    """

    def __init__(self) -> None:
        """Initialize the lock."""
        self._lock = asyncio.Lock()
        self._owner: asyncio.Task[Any] | None = None

    def owned(self) -> bool:
        """Return True if the current task holds the lock."""
        task = asyncio.current_task()
        return task is not None and self._owner is task

    @contextlib.asynccontextmanager
    async def hold(self) -> Any:
        """Hold the lock for the current task (re-entrant)."""
        task = asyncio.current_task()
        if task is not None and self._owner is task:
            yield
            return
        async with self._lock:
            self._owner = task
            try:
                yield
            finally:
                self._owner = None


def _serialized(func: Any) -> Any:
    """Run a command method under the instance's command lock.

    Commands are packet sequences with delays between packets; without the
    lock, a second command (another entity, an automation, a poll) interleaves
    with the first, which breaks the isolated mode switch and lets one command
    clear the other's _mode_switch_target.
    """

    @functools.wraps(func)
    async def wrapper(self: BeurerInstance, *args: Any, **kwargs: Any) -> Any:
        async with self._command_lock.hold():
            result = await func(self, *args, **kwargs)
            # The mode-switch filter may have dropped the only real status (a
            # failed switch): ask once more, now unfiltered.
            if self._filtered_during_switch and self._mode_switch_target is None:
                self._filtered_during_switch = False
                await self._request_status()
            self._schedule_idle_disconnect()
            return result

    return wrapper


# ESPHome / aioesphomeapi report these known-transient situations (the lamp
# drops the link mid-handshake while its GATT stack is not ready yet) only as
# a plain BleakError with this text, there is no dedicated exception type.
_TRANSIENT_GATT_ERRORS = (
    "changed connection status while waiting",
    "BluetoothGATTNotifyResponse",
    "BluetoothGATTErrorResponse",
)


def _is_transient_gatt_error(err: BaseException) -> bool:
    """Return True for a known-transient ESPHome GATT failure."""
    text = str(err)
    return any(marker in text for marker in _TRANSIENT_GATT_ERRORS)


# Smallest TL payload length (byte 6) of a status notification per version
_TL_STATUS_MIN_PAYLOAD = {1: 0x08, 2: 0x0C}


def is_valid_tl_frame(data: bytes | bytearray) -> bool:
    """Return True if data is a complete, uncorrupted TL notification.

    Lamp -> host frames: FE EF 0C len AB BB plen payload[plen - 2] checksum
    55 0D 0A, checksum = plen XOR payload. A 20-byte MTU cuts the RGB status
    (21 bytes) inside the trailer, so the trailer is not required; every byte
    up to the checksum is, which is all the handlers read. A white or RGB
    status must also be long enough for the fields its handler reads.
    """
    if len(data) < 7 or data[0:2] != b"\xfe\xef" or data[4:6] != b"\xab\xbb":
        return False
    plen = data[6]
    checksum_index = 7 + plen - 2
    if plen < 2 or len(data) <= checksum_index:
        return False
    checksum = plen
    for byte in data[7:checksum_index]:
        checksum ^= byte
    if checksum != data[checksum_index]:
        return False
    # A white or RGB status must carry the fields its handler reads; other
    # responses (settings, timer end) put different data at these offsets
    if data[7] != RESP_STATUS or plen < 0x08:
        return True
    return plen >= _TL_STATUS_MIN_PAYLOAD.get(data[8], 0)


def ha_brightness_to_percent(brightness: int) -> int:
    """Convert HA brightness (0-255) to the lamp's 0-100 %.

    Rounds instead of flooring, and keeps any non-zero brightness at
    least 1 %, so HA brightness 1-2 does not turn into 0 %.
    """
    if brightness <= 0:
        return 0
    return max(1, min(100, round(brightness / 255 * 100)))


class BeurerInstance:
    """Representation of a Beurer daylight lamp BLE device."""

    def __init__(  # noqa: PLR0915
        self,
        device: BLEDevice,
        rssi: int | None = None,
        hass: HomeAssistant | None = None,
    ) -> None:
        """Initialize the Beurer instance.

        Args:
            device: BLE device from Home Assistant's Bluetooth stack
            rssi: Initial RSSI value (signal strength)
            hass: Home Assistant instance for accessing Bluetooth APIs
        """
        if device is None:
            raise ValueError("Cannot initialize BeurerInstance with None device")
        if not hasattr(device, "address"):
            raise ValueError(f"Invalid device object: {device}")

        self._mac: str = device.address
        self._ble_device: BLEDevice = device
        self._hass: HomeAssistant | None = hass
        self._entry: Any = None  # Set after creation by async_setup_entry
        self._device_name: str = getattr(device, "name", None) or "Beurer Lamp"
        self._client: BleakClient | None = None
        self._update_callbacks: list[Callable[[], None]] = []
        self._event_listeners: list[Callable[[str, dict[str, Any]], None]] = []
        self._rssi: int | None = rssi

        # Light state
        self._available: bool = False
        self._light_on: bool = False
        self._color_on: bool = False
        self._rgb_color: tuple[int, int, int] = (255, 255, 255)
        self._brightness: int | None = None
        self._color_brightness: int | None = None
        self._effect: str = "Off"
        self._write_uuid: str | None = None
        self._read_uuid: str | None = None
        self._mode: ColorMode = ColorMode.WHITE
        self._supported_effects: list[str] = list(SUPPORTED_EFFECTS)
        self._mode_switch_target: ColorMode | None = None
        # Does the lamp itself back up the on/off state above?
        self._off_replies: int = 0
        # Switched on at the lamp: it then answers every status request with
        # the short "off" packet although it is lit (see _handle_power_button)
        self._lit_by_button: bool = False
        self._last_button_event: float = 0.0
        self._unanswered_status_requests: int = 0
        self._state_unconfirmed: bool = False

        # Connection and timing state
        self._last_command_time: float = 0.0
        self._last_seen: float = time.time()
        self._ble_available: bool = True

        # Diagnostic state
        self._last_raw_notification: str | None = None
        self._last_unknown_notification: str | None = None
        self._last_notification_version: int | None = None
        self._heartbeat_count: int = 0
        self._timer_active: bool = False
        self._timer_minutes: int | None = None
        self._device_permission_granted: bool = False

        # Device settings (from APK reverse engineering)
        self._feedback_enabled: bool | None = None
        self._fade_enabled: bool | None = None
        self._display_setting: int = 0
        self._date_format: int = 0
        self._time_format: int = 0
        # Set once the lamp reported its settings; until then the values
        # above are placeholders that must never be written back
        self._settings_read = asyncio.Event()
        self._last_time_sync: float | None = None

        # Connection health and reconnection
        self._init_connection_state()

        # Therapy tracking and WL90 / WL75
        self._sunrise_simulation: SunriseSimulation | None = None
        self._therapy_tracker: TherapyTracker = TherapyTracker()
        self.simulation_settings = SimulationSettings()
        self._therapy_session_task: asyncio.Task[None] | None = None
        dev_name = getattr(device, "name", None)
        self._is_wl: bool = is_wl_model(dev_name)
        self._is_wl75: bool = is_wl75_model(dev_name)
        self._is_wl90: bool = is_wl90_model(dev_name)
        if self._is_wl75:
            self._wl90: WL90Controller | None = WL75Controller(self)
        elif self._is_wl90 or self._is_wl:
            self._wl90 = WL90Controller(self)
        else:
            self._wl90 = None

    def _init_connection_state(self) -> None:
        """Initialize connection health and reconnection state."""
        self._reconnect_lock: asyncio.Lock = asyncio.Lock()
        self._command_lock = _TaskLock()
        # True while connect() sets up a link (its setup sends packets)
        self._in_connect = False
        self._filtered_during_switch = False
        # Set on unload: no reconnects, the instance is going away.
        self._closing = False
        self._reconnect_backoff: float = RECONNECT_INITIAL_BACKOFF
        self._last_reconnect_attempt: float = 0.0
        self._watchdog_task: asyncio.Task[None] | None = None
        self._reconnect_count: int = 0
        self._command_success_count: int = 0
        self._command_failure_count: int = 0
        self._connection_start_time: float | None = None
        # An established link was lost: the next connection is a reconnect
        self._link_lost: bool = False
        # Until then (monotonic) a lost link keeps showing the last state
        self._state_held_until: float = 0.0
        self._reconnect_loop_active: bool = False
        # "Keep connected" off: the link of a dark lamp is released after
        # IDLE_DISCONNECT_DELAY and only commands connect again
        self._keep_connected: bool = True
        self._link_released: bool = False
        self._idle_disconnect_handle: asyncio.TimerHandle | None = None
        self._signal_health = SignalHealthMonitor()
        self._signal_issue_problem: str | None = None

    def update_ble_device(self, device: BLEDevice) -> None:
        """Update the BLE device reference.

        This is called when a better adapter (e.g., closer proxy) is available.
        """
        if device and device.address == self._mac:
            old_device = self._ble_device
            self._ble_device = device
            LOGGER.debug(
                "Updated BLE device reference for %s (was: %s, now: %s)",
                self._mac,
                getattr(old_device, "name", "unknown"),
                getattr(device, "name", "unknown"),
            )

    def mark_seen(self) -> None:
        """Mark the device as seen (received advertisement)."""
        self._last_seen = time.time()
        was_ble_unavailable = not self._ble_available

        if was_ble_unavailable:
            LOGGER.info("Device %s is now reachable again", self._mac)
            self._ble_available = True
            # Reset backoff when device becomes reachable again
            self._reconnect_backoff = RECONNECT_INITIAL_BACKOFF
            self._safe_create_task(
                self._trigger_update(), "beurer_ble_reachable_update"
            )

        # Auto-reconnect if device needs it
        # The _auto_reconnect method is thread-safe and handles the lock internally
        should_reconnect = (
            not self.is_connected
            and not self._link_released
            and (was_ble_unavailable or not self._available)
        )

        # Apply cooldown to prevent queueing too many reconnect attempts
        # from frequent BLE advertisements
        now = time.time()
        if (
            should_reconnect
            and (now - self._last_reconnect_attempt) < RECONNECT_MIN_INTERVAL
        ):
            LOGGER.debug(
                "Device %s reconnect skipped - cooldown active (%.1fs remaining)",
                self._mac,
                RECONNECT_MIN_INTERVAL - (now - self._last_reconnect_attempt),
            )
            should_reconnect = False

        if should_reconnect:
            LOGGER.debug(
                "Device %s needs reconnect (was_ble_unavailable=%s, is_connected=%s, _available=%s)",
                self._mac,
                was_ble_unavailable,
                self.is_connected,
                self._available,
            )
            self._safe_create_task(self._auto_reconnect(), "beurer_auto_reconnect")

    def mark_unavailable(self) -> None:
        """Mark the device as unavailable (not seen by any adapter)."""
        if self.is_connected:
            # Advertisements may stop while connected; the live link wins.
            LOGGER.debug("Device %s not advertising but connected", self._mac)
            return
        if self._ble_available:
            LOGGER.debug(
                "Device %s marked as unavailable (no BLE advertisements)", self._mac
            )
            self._ble_available = False
            self._available = False
            self._safe_create_task(self._trigger_update(), "beurer_unavailable_update")

    async def _auto_reconnect(self) -> None:
        """Automatically reconnect when device becomes available again.

        Runs as a persistent retry loop with exponential backoff to avoid
        overwhelming the BLE stack. The loop keeps retrying until:
        - Connection succeeds
        - Device becomes BLE unavailable (powered off / out of range)
        - Task is cancelled

        The backoff is reset when:
        - Connection succeeds
        - Device becomes BLE reachable again after being unavailable

        Uses asyncio.Lock per-iteration to prevent parallel connection attempts
        while allowing external state updates (mark_seen) between retries.

        Only one reconnect loop runs at a time. If a loop is already active,
        new calls return immediately (the running loop will pick up state changes).
        """
        # Prevent duplicate reconnect loops (and any reconnect after unload)
        # and none for a dark lamp whose link was released on purpose
        if self._reconnect_loop_active or self._closing or self._link_released:
            LOGGER.debug(
                "Auto-reconnect to %s skipped (already running, unloaded or "
                "link released)",
                self._mac,
            )
            return

        self._reconnect_loop_active = True
        max_attempts = 0  # Safety counter for logging

        try:
            while True:
                max_attempts += 1

                async with self._reconnect_lock:
                    # Check if reconnect is still needed
                    if self._available or self.is_connected:
                        LOGGER.debug(
                            "Auto-reconnect to %s skipped - already connected",
                            self._mac,
                        )
                        self._reconnect_backoff = RECONNECT_INITIAL_BACKOFF
                        return

                    # Check if device is BLE reachable
                    if not self._ble_available:
                        LOGGER.debug(
                            "Auto-reconnect to %s stopped - device not BLE reachable",
                            self._mac,
                        )
                        return

                    self._last_reconnect_attempt = time.time()

                    LOGGER.debug(
                        "Auto-reconnect to %s attempt #%d (backoff: %.1fs)",
                        self._mac,
                        max_attempts,
                        self._reconnect_backoff,
                    )

                # Sleep OUTSIDE the lock so mark_seen() can update state
                await asyncio.sleep(self._reconnect_backoff)

                # Re-check conditions after delay (state may have changed during sleep)
                # Note: mypy thinks these are unreachable because it doesn't understand
                # that state can change during await. These checks ARE necessary.
                if (
                    self._available
                    or self.is_connected
                    or not self._ble_available
                    or self._closing
                ):
                    reason = (  # type: ignore[unreachable]
                        "connected during backoff"
                        if (self._available or self.is_connected)
                        else "device became unreachable"
                    )
                    LOGGER.debug(
                        "Auto-reconnect to %s cancelled - %s",
                        self._mac,
                        reason,
                    )
                    if self._available or self.is_connected:
                        self._reconnect_backoff = RECONNECT_INITIAL_BACKOFF
                    return

                LOGGER.debug(
                    "Auto-reconnecting to %s (attempt #%d)", self._mac, max_attempts
                )

                try:
                    async with self._reconnect_lock:
                        # Final check inside lock before connecting
                        # State can change between the earlier checks and lock acquisition
                        if self._available or self.is_connected:
                            self._reconnect_backoff = RECONNECT_INITIAL_BACKOFF  # type: ignore[unreachable]
                            return

                        connected = await self.connect()

                    if connected:
                        LOGGER.info(
                            "Auto-reconnect to %s successful (attempt #%d)",
                            self._mac,
                            max_attempts,
                        )
                        self._reconnect_backoff = RECONNECT_INITIAL_BACKOFF
                        return  # Success - exit the loop

                    # Show "unknown" once the last state is no longer held
                    await self._trigger_update()

                    # Failed - increase backoff and retry
                    self._reconnect_backoff = min(
                        self._reconnect_backoff * RECONNECT_BACKOFF_MULTIPLIER,
                        RECONNECT_MAX_BACKOFF,
                    )
                    LOGGER.debug(
                        "Auto-reconnect to %s failed (attempt #%d), retrying in %.1fs",
                        self._mac,
                        max_attempts,
                        self._reconnect_backoff,
                    )

                except asyncio.CancelledError:
                    LOGGER.debug("Auto-reconnect to %s cancelled", self._mac)
                    raise  # Re-raise to properly handle cancellation

                except (BleakError, TimeoutError, OSError) as err:
                    self._reconnect_backoff = min(
                        self._reconnect_backoff * RECONNECT_BACKOFF_MULTIPLIER,
                        RECONNECT_MAX_BACKOFF,
                    )
                    LOGGER.warning(
                        "Auto-reconnect to %s failed (attempt #%d): %s (retrying in %.1fs)",
                        self._mac,
                        max_attempts,
                        err,
                        self._reconnect_backoff,
                    )

        finally:
            self._reconnect_loop_active = False

    @property
    def ble_available(self) -> bool:
        """Return True if device is reachable via Bluetooth.

        Device is reachable if:
        - Currently connected (GATT connection active), OR
        - Seen in BLE advertisements
        """
        # If connected, device is definitely reachable
        if self.is_connected:
            return True
        return self._ble_available

    @property
    def last_seen(self) -> float:
        """Return timestamp when device was last seen."""
        return self._last_seen

    @property
    def last_raw_notification(self) -> str | None:
        """Return the last raw notification hex string (for diagnostics)."""
        return self._last_raw_notification

    @property
    def last_unknown_notification(self) -> str | None:
        """Return the last unknown notification hex string (for reverse engineering)."""
        return self._last_unknown_notification

    @property
    def last_notification_version(self) -> int | None:
        """Return the version byte of the last notification."""
        return self._last_notification_version

    @property
    def heartbeat_count(self) -> int:
        """Return the number of heartbeat/ACK packets received."""
        return self._heartbeat_count

    @property
    def timer_active(self) -> bool:
        """Return True if timer is currently active."""
        return self._timer_active

    @property
    def timer_minutes(self) -> int | None:
        """Return remaining timer minutes if active."""
        return self._timer_minutes if self._timer_active else None

    @property
    def is_wl(self) -> bool:
        """Return True if this device is a WL model (supports radio/alarm/music)."""
        return self._is_wl

    @property
    def is_wl75(self) -> bool:
        """Return True if this device is a WL75 model."""
        return self._is_wl75

    @property
    def is_wl90(self) -> bool:
        """Return True if this device is a WL90 model."""
        return self._is_wl90

    @property
    def wl90(self) -> WL90Controller | None:
        """Return the WL90 controller, or None if not a WL90 device."""
        return self._wl90

    @property
    def last_time_sync(self) -> float | None:
        """Return the timestamp of the last successful time sync."""
        return self._last_time_sync

    # Device settings properties (from APK reverse engineering)
    @property
    def feedback_enabled(self) -> bool | None:
        """Return True if device feedback sound is enabled, None if unknown."""
        return self._feedback_enabled

    @property
    def fade_enabled(self) -> bool | None:
        """Return True if smooth fade transitions are enabled, None if unknown."""
        return self._fade_enabled

    # Therapy tracking properties
    @property
    def sunrise_simulation(self) -> SunriseSimulation:
        """Return the sunrise simulation controller."""
        if self._sunrise_simulation is None:
            self._sunrise_simulation = SunriseSimulation(self, self._hass)
        return self._sunrise_simulation

    @property
    def therapy_tracker(self) -> TherapyTracker:
        """Return the therapy tracker."""
        return self._therapy_tracker

    @property
    def therapy_today_minutes(self) -> float:
        """Return therapy minutes accumulated today."""
        return self._therapy_tracker.today_minutes

    @property
    def therapy_week_minutes(self) -> float:
        """Return therapy minutes accumulated this week."""
        return self._therapy_tracker.week_minutes

    @property
    def therapy_goal_reached(self) -> bool:
        """Return True if daily therapy goal is reached."""
        return self._therapy_tracker.goal_reached

    @property
    def therapy_goal_progress_pct(self) -> int:
        """Return progress towards daily goal as percentage."""
        return self._therapy_tracker.goal_progress_pct

    @property
    def therapy_daily_goal(self) -> int:
        """Return daily goal in minutes."""
        return self._therapy_tracker.daily_goal_minutes

    def set_therapy_daily_goal(self, minutes: int) -> None:
        """Set the daily therapy goal.

        Args:
            minutes: Goal in minutes (will be clamped to 1-120 range)
        """
        clamped = max(1, min(120, minutes))
        if clamped != minutes:
            LOGGER.warning(
                "Therapy goal %d minutes clamped to valid range: %d minutes",
                minutes,
                clamped,
            )
        self._therapy_tracker.daily_goal_minutes = clamped
        self._therapy_tracker.notify_changed()
        LOGGER.debug("Set therapy daily goal to %d minutes", clamped)
        self._safe_create_task(self._trigger_update(), "beurer_therapy_goal_update")

    # Connection health metrics properties
    @property
    def reconnect_count(self) -> int:
        """Return the total number of reconnections since startup."""
        return self._reconnect_count

    @property
    def command_success_rate(self) -> int:
        """Return command success rate as percentage (0-100)."""
        total = self._command_success_count + self._command_failure_count
        if total == 0:
            return 100  # No commands yet, assume 100%
        return int(self._command_success_count / total * 100)

    @property
    def connection_uptime_seconds(self) -> int | None:
        """Return seconds since current connection was established."""
        if self._connection_start_time is None or not self.is_connected:
            return None
        return int(time.time() - self._connection_start_time)

    @property
    def total_commands(self) -> int:
        """Return total number of commands sent."""
        return self._command_success_count + self._command_failure_count

    @property
    def keep_connected(self) -> bool:
        """Return True if the link is held while the lamp is dark."""
        return self._keep_connected

    async def set_keep_connected(self, keep: bool) -> None:
        """Hold the link all the time, or release it whenever the lamp is dark.

        Released, every command still connects on demand.
        """
        self._keep_connected = keep
        if not keep:
            self._schedule_idle_disconnect()
            return
        self._cancel_idle_disconnect()
        self._link_released = False
        if not self.is_connected and not await self.connect():
            self._safe_create_task(self._auto_reconnect(), "beurer_keep_connected")

    def _may_release_link(self) -> bool:
        """Return True if the link may go: setting off and lamp known to be dark."""
        return (
            not self._keep_connected
            and not self._state_unconfirmed
            and not (self._light_on or self._color_on)
        )

    def _cancel_idle_disconnect(self) -> None:
        if self._idle_disconnect_handle is not None:
            self._idle_disconnect_handle.cancel()
            self._idle_disconnect_handle = None

    def _schedule_idle_disconnect(self) -> None:
        """(Re)start the countdown to releasing the link of a dark lamp."""
        self._cancel_idle_disconnect()
        if self._closing or not self.is_connected or not self._may_release_link():
            return
        self._idle_disconnect_handle = asyncio.get_running_loop().call_later(
            IDLE_DISCONNECT_DELAY, self._idle_disconnect_due
        )

    def _idle_disconnect_due(self) -> None:
        self._idle_disconnect_handle = None
        self._safe_create_task(self._release_link(), "beurer_idle_disconnect")

    async def _release_link(self) -> None:
        """Drop the link of a dark lamp, unless a command needs it meanwhile."""
        async with self._command_lock.hold():
            if not self.is_connected or not self._may_release_link():
                return
            LOGGER.debug("Releasing the link to dark %s", self._device_name)
            self._link_released = True
            await self.disconnect()
            await self._trigger_update()

    def _on_disconnect(self, client: BleakClient) -> None:
        """Handle disconnection callback."""
        if self._client is not None and client is not self._client:
            # A replaced client going away must not tear down the live one.
            LOGGER.debug("Ignoring disconnect of a stale client for %s", self._mac)
            return
        if self._closing:
            return
        if self._available and self._may_release_link():
            # Dark and not to be held, e.g. switched off with its button
            self._link_released = True
        LOGGER.info(
            "Disconnected from %s%s",
            self._mac,
            "" if self._link_released else " - will attempt reconnect",
        )
        if self._connection_start_time is not None and not self._link_released:
            self._link_lost = True
        # Only here, once the link is really gone: disconnect() can fail and
        # leave the link up, and it must stay usable then.
        self._write_uuid = None
        self._read_uuid = None
        self._reset_connection_state()
        if self._update_callbacks:
            self._safe_create_task(self._trigger_update(), "beurer_disconnect_update")

        # Trigger auto-reconnect after disconnect (if device is still BLE reachable)
        # The _auto_reconnect method is thread-safe and handles concurrency internally
        if self._ble_available and not self._link_released:
            LOGGER.debug(
                "Device %s still BLE reachable, scheduling reconnect", self._mac
            )
            self._safe_create_task(
                self._auto_reconnect(), "beurer_disconnect_reconnect"
            )

    def _reset_connection_state(self) -> None:
        """Forget everything that belonged to the link that just ended.

        Shared by disconnect() and the disconnect callback, so both teardown
        paths leave the same state. The last on/off and color values stay:
        is_on keeps reporting them for STATE_HOLD_SECONDS and then unknown,
        and turn_on restores the colour settings from them.
        """
        self._stop_watchdog()
        if self._available:
            self._state_held_until = time.monotonic() + STATE_HOLD_SECONDS
        self._available = False
        self._connection_start_time = None
        # The light state is unknown while disconnected: pause the session
        # instead of counting minutes that may not be real.
        self._reconcile_therapy()

    def _safe_create_task(
        self, coro: Coroutine[Any, Any, None], name: str | None = None
    ) -> asyncio.Task[None] | None:
        """Create an asyncio task with error handling.

        This prevents unhandled exceptions in fire-and-forget tasks from
        being silently lost. Uses Home Assistant's task creation when available.

        Args:
            coro: The coroutine to run
            name: Optional name for the task (for debugging)

        Returns:
            The created task, or None if task creation failed.
        """
        task_name = name or f"beurer_task_{self._mac}"

        async def _wrapped() -> None:
            try:
                await coro
            except asyncio.CancelledError:
                LOGGER.debug(
                    "Background task '%s' cancelled for %s", task_name, self._mac
                )
                raise  # Re-raise to properly signal cancellation
            except (BleakError, TimeoutError, OSError, BeurerError) as err:
                LOGGER.error(
                    "Error in background task '%s' for %s: %s",
                    task_name,
                    self._mac,
                    err,
                )

        try:
            # Prefer Home Assistant's task creation if available
            if self._hass is not None:
                return self._hass.async_create_background_task(
                    _wrapped(),
                    task_name,
                )
            # Fallback for standalone usage
            return asyncio.create_task(_wrapped(), name=task_name)
        except RuntimeError:
            # No event loop running (e.g., during shutdown)
            LOGGER.debug(
                "Could not create task '%s' - no event loop running", task_name
            )
            return None

    def _start_watchdog(self) -> None:
        """Start the connection watchdog task.

        The watchdog monitors connection health and triggers reconnection
        if the connection becomes stale (no data received for too long).
        """
        self._stop_watchdog()  # Cancel any existing watchdog

        async def _watchdog_loop() -> None:
            """Periodically check connection health."""
            try:
                while True:
                    try:
                        await asyncio.sleep(CONNECTION_WATCHDOG_INTERVAL)

                        if not self.is_connected:
                            LOGGER.debug(
                                "Watchdog: %s not connected, stopping", self._mac
                            )
                            break

                        # Only treat silence as "stale" when the lamp is on:
                        # an off lamp legitimately sends no notifications,
                        # and TL100 stops advertising in some power states,
                        # so a long silent stretch is normal and must not
                        # trigger a reconnect.
                        time_since_data = time.time() - self._last_seen
                        if (
                            self.is_on is True
                            and time_since_data > CONNECTION_STALE_TIMEOUT
                        ):
                            LOGGER.warning(
                                "Watchdog: Connection to %s appears stale "
                                "(%.0fs without data while light on), "
                                "forcing reconnect",
                                self._mac,
                                time_since_data,
                            )
                            # Disconnect (not in the middle of a command) and
                            # let auto-reconnect handle it
                            async with self._command_lock.hold():
                                await self.disconnect()
                            if self._ble_available:
                                self._safe_create_task(
                                    self._auto_reconnect(),
                                    "beurer_watchdog_reconnect",
                                )
                            break
                        LOGGER.debug(
                            "Watchdog: %s healthy (last data %.0fs ago)",
                            self._mac,
                            time_since_data,
                        )

                    except asyncio.CancelledError:
                        LOGGER.debug("Watchdog: %s cancelled", self._mac)
                        raise  # Re-raise to exit the loop

                    except (BleakError, TimeoutError, OSError) as err:
                        LOGGER.error("Watchdog: Error for %s: %s", self._mac, err)
                        break  # Exit loop on unexpected error

            finally:
                # Clear the reference only if it still points at this loop: a
                # restarted watchdog must not lose its own reference (it could
                # then no longer be stopped).
                if self._watchdog_task is asyncio.current_task():
                    self._watchdog_task = None
                LOGGER.debug("Watchdog: %s exited", self._mac)

        # Store task reference for proper cleanup
        self._watchdog_task = self._safe_create_task(
            _watchdog_loop(),
            f"beurer_watchdog_{self._mac}",
        )
        if self._watchdog_task:
            LOGGER.debug("Started connection watchdog for %s", self._mac)

    def _stop_watchdog(self) -> None:
        """Stop the connection watchdog task."""
        try:
            current = asyncio.current_task()
        except RuntimeError:
            current = None
        # The watchdog calls disconnect() itself; cancelling its own task there
        # aborted the disconnect half-way and left the dead link "connected".
        if self._watchdog_task is not None and self._watchdog_task is not current:
            self._watchdog_task.cancel()
            # Don't set to None here - the finally block in the task will do it
            LOGGER.debug("Stopping connection watchdog for %s", self._mac)

    def set_update_callback(self, callback: Callable[[], None] | None) -> None:
        """Register or unregister a callback for state updates."""
        if callback is None:
            return
        if callback not in self._update_callbacks:
            self._update_callbacks.append(callback)

    def remove_update_callback(self, callback: Callable[[], None]) -> None:
        """Remove a callback from state updates."""
        if callback in self._update_callbacks:
            self._update_callbacks.remove(callback)

    def add_event_listener(
        self, listener: Callable[[str, dict[str, Any]], None]
    ) -> Callable[[], None]:
        """Register a listener for lamp events (see LAMP_EVENT_TYPES).

        Returns:
            A callable that removes the listener again.
        """
        self._event_listeners.append(listener)

        def _remove() -> None:
            if listener in self._event_listeners:
                self._event_listeners.remove(listener)

        return _remove

    def notify_state_changed(self) -> None:
        """Push the current state to entities (e.g. simulation progress)."""
        for callback in list(self._update_callbacks):
            callback()

    def emit_lamp_event(
        self, event_type: str, data: dict[str, Any] | None = None
    ) -> None:
        """Notify listeners (the event entity) of a momentary lamp event."""
        LOGGER.debug("Lamp event %s on %s: %s", event_type, self._mac, data)
        for listener in list(self._event_listeners):
            try:
                listener(event_type, data or {})
            except Exception:  # noqa: BLE001 - a broken listener must not stop BLE handling
                LOGGER.exception("Error in lamp event listener for %s", self._mac)

    @property
    def mac(self) -> str:
        """Return the MAC address."""
        return self._mac

    @property
    def name(self) -> str:
        """Return the lamp's name (used in error messages)."""
        return self._device_name

    @_serialized
    async def send_command(self, *messages: list[int]) -> None:
        """Send one or more command packets as one serialized command.

        This is the entry point for code outside this class (WL75/WL90
        controllers, the raw command service).

        Raises:
            BeurerError: If a packet could not be delivered.
        """
        for message in messages:
            await self._send_packet(message)

    @property
    def is_on(self) -> bool | None:
        """Return True if lamp is on, None if unknown/unavailable.

        This is derived from the internal _light_on and _color_on state.
        Returns None when device state is unknown (not yet connected,
        disconnected for a while, or the lamp stopped answering status
        requests). A radio link drops now and then and is back within
        seconds; that alone does not make the state unknown.
        """
        if self._link_released and not self.is_connected:
            # Only the link of a dark lamp is released
            return False
        if self._state_unconfirmed:
            return None
        if not self._available and time.monotonic() >= self._state_held_until:
            return None
        return self._light_on or self._color_on

    @property
    def rgb_color(self) -> tuple[int, int, int]:
        """Return the RGB color."""
        return self._rgb_color

    @property
    def color_brightness(self) -> int | None:
        """Return the color mode brightness."""
        return self._color_brightness

    @property
    def white_brightness(self) -> int | None:
        """Return the white mode brightness."""
        return self._brightness

    @property
    def effect(self) -> str:
        """Return the current effect."""
        return self._effect

    @property
    def color_mode(self) -> ColorMode:
        """Return the current color mode."""
        return self._mode

    def set_color_mode(self, mode: ColorMode) -> None:
        """Set the color mode.

        This is used by the light platform to prepare the mode before sending commands.
        """
        self._mode = mode

    @property
    def supported_effects(self) -> list[str]:
        """Return list of supported effects."""
        return self._supported_effects

    @property
    def color_on(self) -> bool:
        """Return True if color/RGB mode is active.

        This property exposes the internal color state for use by
        the light platform when determining which mode is active.
        """
        return self._color_on

    @property
    def white_on(self) -> bool:
        """Return True if white mode is active.

        This property exposes the internal white state for use by
        the light platform when determining which mode is active.
        """
        return self._light_on

    @property
    def rssi(self) -> int | None:
        """Return the RSSI signal strength."""
        return self._rssi

    def update_rssi(self, rssi: int | None) -> None:
        """Update the RSSI value."""
        if rssi is None:
            return
        if rssi != self._rssi:
            self._rssi = rssi
            LOGGER.debug("Updated RSSI for %s: %d dBm", self._mac, rssi)
        self._signal_health.record_rssi(rssi, time.time())
        self._update_signal_issue()

    @property
    def available(self) -> bool:
        """Return True if a command can reach the lamp.

        That is while connected, or while Home Assistant's Bluetooth stack
        sees it advertising: a command then reconnects by itself. A lamp no
        adapter has seen for minutes cannot be connected either, so it is
        reported unavailable instead of failing every command.
        """
        return self.is_connected or self._ble_available

    @property
    def is_connected(self) -> bool:
        """Return True if connected to the device."""
        return self._client.is_connected if self._client else False

    @property
    def write_uuid(self) -> str | None:
        """Return the write characteristic UUID."""
        return self._write_uuid

    @property
    def read_uuid(self) -> str | None:
        """Return the read characteristic UUID."""
        return self._read_uuid

    def _find_effect_index(self, effect: str | None) -> int:
        """Find the index of an effect."""
        if effect is None:
            return 0
        try:
            return self._supported_effects.index(effect)
        except ValueError:
            LOGGER.debug(
                "Effect '%s' not in supported list, defaulting to 'Off'", effect
            )
            return 0

    def _calculate_checksum(self, length: int, data: list[int]) -> int:
        """Calculate packet checksum."""
        result = length
        for byte in data:
            result ^= byte
        return result

    async def _ensure_connected(self) -> None:
        """Connect if needed.

        Raises:
            BeurerConnectionError: If no connection could be established.
        """
        if self._client is not None and self._client.is_connected:
            return
        if self._in_connect:
            # The link dropped during the connection setup: fail that setup
            # instead of starting a nested connect.
            raise BeurerConnectionError(self._device_name, self._mac)
        if not await self.connect():
            raise BeurerConnectionError(self._device_name, self._mac)

    async def _write(self, data: bytearray) -> None:
        """Write one packet to the connected device.

        Every packet goes through here, so this is where MIN_COMMAND_INTERVAL
        is kept: also inside a command, during the connection setup and for a
        packet that is sent again.

        On a failed write the dead link is torn down, so the next send
        reconnects.

        Raises:
            BeurerWriteError: If the write timed out or failed.
        """
        elapsed = time.monotonic() - self._last_command_time
        if elapsed < MIN_COMMAND_INTERVAL:
            await asyncio.sleep(MIN_COMMAND_INTERVAL - elapsed)

        if self._client is None or not self._write_uuid:
            self._command_failure_count += 1
            raise BeurerWriteError(self._device_name)

        LOGGER.debug("Writing to %s: %s", self._mac, data.hex())
        try:
            # Explicit 6s timeout matching Beurer LightUp APK's
            # TimeOutRequestProxy (bleak default is ~30s)
            await asyncio.wait_for(
                self._client.write_gatt_char(self._write_uuid, data),
                timeout=COMMAND_TIMEOUT,
            )
        except (TimeoutError, BleakError, OSError) as err:
            LOGGER.warning(
                "Write to %s failed: %s", self._mac, err or type(err).__name__
            )
            self._command_failure_count += 1
            await self.disconnect()
            raise BeurerWriteError(self._device_name) from err
        finally:
            self._last_command_time = time.monotonic()

        self._command_success_count += 1
        # A successful GATT write proves the BLE link is alive even if the
        # lamp does not push notifications back (some firmware / proxy
        # combinations suppress notify deliveries), so the watchdog must
        # not tear the connection down.
        self._last_seen = time.time()

    def _frame_packet(self, message: list[int]) -> bytearray:
        """Wrap command bytes in the model's packet framing."""
        length = len(message)
        if self._is_wl75:
            # WL75 packet framing from APK (WL75Wrapper): header FE EF, then
            # plen (message length + 1), the message bytes and a checksum
            # (plen XOR every message byte). No outer length, magic or trailer.
            plen = length + 1
            checksum = plen
            for byte in message:
                checksum ^= byte
            return bytearray([0xFE, 0xEF, plen, *message, checksum])

        plen = length + 2  # payload_len includes command bytes + checksum
        checksum = plen
        for byte in message:
            checksum ^= byte
        # Packet format from btsnoop analysis:
        # header FE EF 0A, outer_len = command_len + 7, magic AB AA,
        # payload_len = command_len + 2, command bytes, checksum
        # (plen XOR cmd_bytes), trailer 55 0D 0A
        return bytearray(
            [
                0xFE,
                0xEF,
                0x0A,
                length + 7,
                0xAB,
                0xAA,
                plen,
                *message,
                checksum,
                0x55,
                0x0D,
                0x0A,
            ]
        )

    async def _send_packet(self, message: list[int]) -> None:
        """Send a command packet to the device.

        Connects first if needed. A packet lost to a dead link (e.g.
        turn_off's OFF WHITE) is sent once more over a fresh connection.

        Raises:
            BeurerConnectionError: If the lamp cannot be reached.
            BeurerWriteError: If the packet could not be delivered.
        """
        if not self._command_lock.owned():
            # Commands are packet sequences; one sent outside the command lock
            # can land inside another command's isolated mode switch, which
            # freezes the lamp firmware. Use send_command() from outside.
            raise RuntimeError("_send_packet called without the command lock")
        packet = self._frame_packet(message)
        await self._ensure_connected()

        try:
            await self._write(packet)
        except BeurerWriteError:
            if self._closing:
                raise
            LOGGER.warning("Retrying command to %s after link error", self._mac)
            await self._ensure_connected()
            await self._write(packet)

    async def _switch_to_mode(self, mode_byte: int) -> None:
        """Perform isolated mode switch with extended firmware settle.

        Some Beurer firmwares crash when functional commands (brightness,
        color, effect) follow CMD_MODE too closely. This helper sends only
        the mode switch, requests a confirmation status, and waits for the
        device to settle before the caller emits any further packets.
        """
        LOGGER.debug("Switching device %s to mode 0x%02X", self._mac, mode_byte)
        if self._is_wl75:
            if mode_byte == MODE_WHITE:
                await self._send_packet([CMD_WL75_MOODLIGHT_SWITCH, 0])
                await asyncio.sleep(COMMAND_DELAY)
                await self._send_packet([CMD_WL75_LIGHT_SWITCH, 1])
                await asyncio.sleep(MODE_CHANGE_DELAY)
                await self._send_packet([CMD_WL75_LIGHT_STATUS])
            else:
                await self._send_packet([CMD_WL75_LIGHT_SWITCH, 0])
                await asyncio.sleep(COMMAND_DELAY)
                await self._send_packet([CMD_WL75_MOODLIGHT_SWITCH, 1])
                await asyncio.sleep(MODE_CHANGE_DELAY)
                await self._send_packet([CMD_WL75_MOODLIGHT_STATUS])
            await asyncio.sleep(MODE_SWITCH_SETTLE_DELAY)
            return

        await self._send_packet([CMD_MODE, mode_byte])
        await asyncio.sleep(MODE_CHANGE_DELAY)
        await self._send_packet([CMD_STATUS, mode_byte])
        await asyncio.sleep(MODE_SWITCH_SETTLE_DELAY)

    @_serialized
    async def set_color(
        self, rgb: tuple[int, int, int], _from_turn_on: bool = False
    ) -> None:
        """Set RGB color.

        Args:
            rgb: Tuple of (red, green, blue) values (0-255 each)
            _from_turn_on: Internal flag to prevent recursion during turn_on
        """
        # Ensure RGB values are integers (color_temperature_to_rgb may return floats)
        r, g, b = int(rgb[0]), int(rgb[1]), int(rgb[2])
        LOGGER.debug("Setting color R=%d, G=%d, B=%d for %s", r, g, b, self._mac)

        self._mode = ColorMode.RGB
        self._rgb_color = (r, g, b)

        self._mode_switch_target = ColorMode.RGB
        try:
            if self._is_wl75:
                # Ensure device exits any running animated scene to display static color
                self._effect = "Off"
                await self._send_packet([CMD_WL75_MOODLIGHT_SCENE, 0])
                await asyncio.sleep(COMMAND_DELAY)

                if not self._color_on:
                    LOGGER.debug("Activating WL75 RGB mode")
                    await self._switch_to_mode(MODE_RGB)
                    self._color_on = True
                    self._light_on = False
                    self._available = True
                await self._send_packet([CMD_WL75_MOODLIGHT_COLOR, r, g, b])
                await asyncio.sleep(COMMAND_DELAY)
                await self._request_status()
                return

            # Activate RGB mode if not already active
            if not self._color_on:
                LOGGER.debug("Activating RGB mode")
                await self._switch_to_mode(MODE_RGB)
                self._color_on = True
                self._light_on = False
                self._available = True
                # Only set effect to Off if we're switching modes
                if self._effect != "Off":
                    self._effect = "Off"
                    await self._send_packet([CMD_EFFECT, 0])
                    await asyncio.sleep(COMMAND_DELAY)

            await self._send_packet([CMD_COLOR, r, g, b])
            await asyncio.sleep(COMMAND_DELAY)
            # Push the optimistic state: the confirming status equals it and
            # would not count as a change (same as turn_off).
            await self._trigger_update()
            await self._request_status()
        finally:
            self._mode_switch_target = None

    @_serialized
    async def set_color_with_brightness(
        self,
        rgb: tuple[int, int, int],
        brightness: int | None = None,
    ) -> None:
        """Set RGB color and brightness atomically.

        This method combines color and brightness setting to avoid
        intermediate states where the color changes but brightness is wrong.

        Args:
            rgb: Tuple of (red, green, blue) values (0-255 each)
            brightness: Brightness value (0-255), or None to keep current
        """
        r, g, b = int(rgb[0]), int(rgb[1]), int(rgb[2])
        LOGGER.debug(
            "Setting color R=%d, G=%d, B=%d with brightness=%s for %s",
            r,
            g,
            b,
            brightness,
            self._mac,
        )

        self._mode = ColorMode.RGB
        self._rgb_color = (r, g, b)

        self._mode_switch_target = ColorMode.RGB
        try:
            if self._is_wl75:
                # Ensure device exits any running animated scene to display static color
                self._effect = "Off"
                await self._send_packet([CMD_WL75_MOODLIGHT_SCENE, 0])
                await asyncio.sleep(COMMAND_DELAY)

                if not self._color_on:
                    LOGGER.debug("Activating WL75 RGB mode")
                    await self._switch_to_mode(MODE_RGB)
                    self._color_on = True
                    self._light_on = False
                    self._available = True

                await self._send_packet([CMD_WL75_MOODLIGHT_COLOR, r, g, b])
                await asyncio.sleep(COMMAND_DELAY)

                target_brightness = (
                    int(brightness)
                    if brightness is not None
                    else (self._color_brightness or self._brightness or 255)
                )
                self._color_brightness = target_brightness
                brightness_percent = ha_brightness_to_percent(target_brightness)
                await self._send_packet(
                    [CMD_WL75_MOODLIGHT_BRIGHTNESS, brightness_percent]
                )
                await asyncio.sleep(COMMAND_DELAY)

                await self._request_status()
                return

            # Activate RGB mode if not already active
            if not self._color_on:
                LOGGER.debug("Activating RGB mode")
                await self._switch_to_mode(MODE_RGB)
                self._color_on = True
                self._light_on = False
                self._available = True

            # Always clear effect when setting a specific color
            # This ensures no rainbow/animation overrides the color
            if self._effect != "Off":
                LOGGER.debug("Clearing effect (was: %s)", self._effect)
                self._effect = "Off"
                await self._send_packet([CMD_EFFECT, 0])
                await asyncio.sleep(COMMAND_DELAY)

            # Set color
            await self._send_packet([CMD_COLOR, r, g, b])
            await asyncio.sleep(COMMAND_DELAY)

            # Set brightness if provided
            if brightness is not None:
                brightness = int(brightness)
                self._color_brightness = brightness
                brightness_percent = ha_brightness_to_percent(brightness)
                await self._send_packet([CMD_BRIGHTNESS, MODE_RGB, brightness_percent])
                await asyncio.sleep(COMMAND_DELAY)

            # Single status request at the end
            # Push the optimistic state: the confirming status equals it and
            # would not count as a change (same as turn_off).
            await self._trigger_update()
            await self._request_status()
        finally:
            self._mode_switch_target = None

    @_serialized
    async def set_color_with_brightness_fast(  # noqa: PLR0915
        self,
        rgb: tuple[int, int, int],
        brightness: int | None = None,
    ) -> None:
        """Set RGB color and brightness with minimal BLE overhead.

        Optimized for rapid sequential updates (like sunrise/sunset simulations).
        Skips redundant mode switches, effect clears, and status requests.

        Args:
            rgb: Tuple of (red, green, blue) values (0-255 each)
            brightness: Brightness value (0-255), or None to keep current
        """
        r, g, b = int(rgb[0]), int(rgb[1]), int(rgb[2])

        if self._is_wl75:
            if not self._color_on:
                LOGGER.debug("Fast color: Activating WL75 RGB mode")
                self._mode_switch_target = ColorMode.RGB
                try:
                    await self._switch_to_mode(MODE_RGB)
                    self._color_on = True
                    self._light_on = False
                    self._mode = ColorMode.RGB

                    if self._effect != "Off":
                        self._effect = "Off"
                        await self._send_packet([CMD_WL75_MOODLIGHT_SCENE, 0])
                        await asyncio.sleep(COMMAND_DELAY)
                finally:
                    self._mode_switch_target = None

            self._rgb_color = (r, g, b)
            self._available = True

            await self._send_packet([CMD_WL75_MOODLIGHT_COLOR, r, g, b])
            await asyncio.sleep(COMMAND_DELAY)

            if brightness is not None:
                brightness = int(brightness)
                self._color_brightness = brightness
                brightness_percent = ha_brightness_to_percent(brightness)
                await self._send_packet(
                    [CMD_WL75_MOODLIGHT_BRIGHTNESS, brightness_percent]
                )
                await asyncio.sleep(COMMAND_DELAY)
            # Push the new color like the TL path does (WL75 only sends ACKs)
            await self._trigger_update()
            return

        # Only switch mode if not already in RGB mode
        if not self._color_on:
            LOGGER.debug("Fast color: Activating RGB mode")
            # Lightweight guard only around mode-switch part (no _request_status here)
            self._mode_switch_target = ColorMode.RGB
            try:
                await self._switch_to_mode(MODE_RGB)
                self._color_on = True
                self._light_on = False
                self._mode = ColorMode.RGB

                # Clear effect only on first call (mode switch)
                if self._effect != "Off":
                    LOGGER.debug("Fast color: Clearing effect")
                    self._effect = "Off"
                    await self._send_packet([CMD_EFFECT, 0])
                    await asyncio.sleep(COMMAND_DELAY)
            finally:
                self._mode_switch_target = None

        # Update internal state
        self._rgb_color = (r, g, b)
        self._available = True

        # Set color
        await self._send_packet([CMD_COLOR, r, g, b])
        await asyncio.sleep(COMMAND_DELAY)

        # Set brightness if provided
        if brightness is not None:
            brightness = int(brightness)
            self._color_brightness = brightness
            brightness_percent = ha_brightness_to_percent(brightness)
            await self._send_packet([CMD_BRIGHTNESS, MODE_RGB, brightness_percent])
            await asyncio.sleep(COMMAND_DELAY)

        # No status request - caller can request if needed; push the new
        # color so sunrise/sunset steps show up in HA.
        await self._trigger_update()

    @_serialized
    async def set_color_brightness(
        self,
        brightness: float | None,
        _from_turn_on: bool = False,
        *,
        confirm: bool = True,
    ) -> None:
        """Set color mode brightness (0-255).

        Args:
            brightness: Brightness value (0-255), defaults to 255 if None
            _from_turn_on: Internal flag to prevent recursion during turn_on
            confirm: Ask the lamp for its state afterwards (off between the
                steps of a fade, to keep the number of packets low)
        """
        brightness = 255 if brightness is None else int(brightness)

        LOGGER.debug("Setting color brightness to %d for %s", brightness, self._mac)
        self._color_brightness = brightness

        self._mode_switch_target = ColorMode.RGB
        try:
            if self._is_wl75:
                if not self._color_on:
                    LOGGER.debug("Switching to WL75 RGB mode for brightness change")
                    self._mode = ColorMode.RGB
                    await self._switch_to_mode(MODE_RGB)
                    self._color_on = True
                    self._light_on = False
                    self._available = True

                brightness_percent = ha_brightness_to_percent(brightness)
                await self._send_packet(
                    [CMD_WL75_MOODLIGHT_BRIGHTNESS, brightness_percent]
                )
                await asyncio.sleep(COMMAND_DELAY)
                if confirm:
                    await self._request_status()
                return

            # If not in RGB mode, switch to it first
            if not self._color_on:
                LOGGER.debug("Switching to RGB mode for brightness change")
                self._mode = ColorMode.RGB
                await self._switch_to_mode(MODE_RGB)
                self._color_on = True
                self._light_on = False
                self._available = True

            brightness_percent = ha_brightness_to_percent(brightness)
            await self._send_packet([CMD_BRIGHTNESS, MODE_RGB, brightness_percent])
            await asyncio.sleep(COMMAND_DELAY)
            # Push the optimistic state: the confirming status equals it and
            # would not count as a change (same as turn_off).
            await self._trigger_update()
            if confirm:
                await self._request_status()
        finally:
            self._mode_switch_target = None

    @_serialized
    async def sync_time(self) -> None:
        """Sync current time from Home Assistant to the device.

        Sends the current date/time so the device clock stays accurate.
        Uses Home Assistant local time so the lamp clock displays the correct local hour.

        Raises:
            BeurerError: If the command could not be delivered.
        """
        now = dt_util.now()

        LOGGER.info(
            "Syncing time to %s: %s (tz=%s)",
            self._mac,
            now.strftime("%Y-%m-%d %H:%M:%S"),
            now.tzinfo,
        )

        if self._is_wl75:
            await self._send_packet(
                [
                    CMD_WL75_TIME_SYNC,
                    now.second,
                    now.minute,
                    now.hour,
                    now.day,
                    now.month,
                    now.year - 2000,
                ]
            )
        else:
            await self._send_packet(
                [
                    CMD_TIME_SYNC,
                    now.second,
                    now.minute,
                    now.hour,
                    now.isoweekday(),  # 1=Monday, 7=Sunday
                    now.day,
                    now.month,
                    now.year - 2000,
                ]
            )
        self._last_time_sync = time.time()
        await asyncio.sleep(COMMAND_DELAY)

    @_serialized
    async def query_settings(self) -> None:
        """Query device settings (feedback, fade, display, date/time format).

        Response will be handled by _handle_settings_notification.
        """
        LOGGER.debug("Querying settings from %s", self._mac)
        cmd = CMD_WL75_SETTINGS_READ if self._is_wl75 else CMD_SETTINGS_READ
        await self._send_packet([cmd])
        await asyncio.sleep(COMMAND_DELAY)

    async def _ensure_settings_read(self) -> None:
        """Read the settings first if the lamp has not reported them yet.

        The settings write carries display, date and time format too: with
        the placeholders it would reset them on the lamp.
        """
        if self._settings_read.is_set():
            return
        cmd = CMD_WL75_SETTINGS_READ if self._is_wl75 else CMD_SETTINGS_READ
        await self._send_packet([cmd])
        try:
            async with asyncio.timeout(COMMAND_TIMEOUT):
                await self._settings_read.wait()
        except TimeoutError as err:
            raise BeurerSettingsUnknownError(self._device_name) from err

    @_serialized
    async def set_feedback(self, enabled: bool) -> None:
        """Set device feedback sound (beep on button press).

        Args:
            enabled: True to enable feedback sound, False to disable.
        """
        LOGGER.info("Setting feedback sound to %s on %s", enabled, self._mac)
        await self._ensure_settings_read()
        # APK inverts the value: 0 = enabled, 1 = disabled
        feedback_value = 0 if enabled else 1
        if self._is_wl75:
            await self._send_packet(
                [
                    CMD_WL75_SETTINGS_WRITE,
                    self._display_setting,
                    self._date_format,
                    self._time_format,
                    feedback_value,
                ]
            )
        else:
            await self._send_packet(
                [
                    CMD_SETTINGS_WRITE,
                    self._display_setting,
                    self._date_format,
                    self._time_format,
                    feedback_value,
                    0 if self._fade_enabled else 1,
                ]
            )
        self._feedback_enabled = enabled
        await asyncio.sleep(COMMAND_DELAY)
        await self._trigger_update()

    @_serialized
    async def set_fade(self, enabled: bool) -> None:
        """Set smooth fade transitions (not on WL75, which has no fade).

        Args:
            enabled: True to enable fade transitions, False to disable.
        """
        if self._is_wl75:
            raise BeurerNotSupportedError(self._device_name)

        LOGGER.info("Setting fade to %s on %s", enabled, self._mac)
        await self._ensure_settings_read()
        # APK inverts the value: 0 = enabled, 1 = disabled
        fade_value = 0 if enabled else 1
        await self._send_packet(
            [
                CMD_SETTINGS_WRITE,
                self._display_setting,
                self._date_format,
                self._time_format,
                0 if self._feedback_enabled else 1,
                fade_value,
            ]
        )
        self._fade_enabled = enabled
        await asyncio.sleep(COMMAND_DELAY)
        await self._trigger_update()

    @_serialized
    async def set_white(
        self,
        intensity: float | None,
        _from_turn_on: bool = False,
        *,
        confirm: bool = True,
    ) -> None:
        """Set white light intensity (0-255).

        Args:
            intensity: Intensity value (0-255), defaults to 255 if None
            _from_turn_on: Internal flag to prevent recursion during turn_on
            confirm: Ask the lamp for its state afterwards (off between the
                steps of a fade, to keep the number of packets low)
        """
        intensity = 255 if intensity is None else int(intensity)

        LOGGER.debug("Setting white intensity to %d for %s", intensity, self._mac)
        self._mode = ColorMode.WHITE
        self._brightness = intensity

        # Guard wraps entire sequence: mode switch + brightness + status request.
        # This ensures stale RGB notifications from _request_status() don't
        # overwrite the new white state (fixes sunrise→white race condition).
        self._mode_switch_target = ColorMode.WHITE
        try:
            if self._is_wl75:
                if not self._light_on or self._color_on:
                    LOGGER.debug("Activating WL75 white mode")
                    await self._switch_to_mode(MODE_WHITE)
                    self._light_on = True
                    self._color_on = False
                    self._available = True

                intensity_percent = ha_brightness_to_percent(intensity)
                await self._send_packet([CMD_WL75_LIGHT_BRIGHTNESS, intensity_percent])
                await asyncio.sleep(COMMAND_DELAY)
                if confirm:
                    await self._request_status()
                return

            # Switch to white mode if not already active
            if not self._light_on or self._color_on:
                LOGGER.debug(
                    "Activating white mode (light_on=%s, color_on=%s)",
                    self._light_on,
                    self._color_on,
                )
                await self._switch_to_mode(MODE_WHITE)
                self._light_on = True
                self._color_on = False
                self._available = True

            intensity_percent = ha_brightness_to_percent(intensity)
            # Cap at 99% to work around firmware bug where 100% in white mode
            # causes some devices to switch to red/RGB mode (see Deadolus#11)
            if intensity_percent == 100:
                intensity_percent = 99
            await self._send_packet([CMD_BRIGHTNESS, MODE_WHITE, intensity_percent])
            await asyncio.sleep(COMMAND_DELAY)
            # Push the optimistic state: the confirming status equals it and
            # would not count as a change (same as turn_off).
            await self._trigger_update()
            if confirm:
                await self._request_status()
        finally:
            self._mode_switch_target = None

    @_serialized
    async def set_effect(self, effect: str | None, _from_turn_on: bool = False) -> None:
        """Set light effect.

        Args:
            effect: Effect name from supported_effects list, defaults to "Off"
            _from_turn_on: Internal flag to prevent recursion during turn_on
        """
        if effect is None:
            effect = "Off"

        LOGGER.debug("Setting effect to '%s' for %s", effect, self._mac)
        self._effect = effect

        if effect == "Off" and not self._color_on:
            # Nothing to stop; switching to RGB here lit the RGB LEDs while
            # native white was on.
            await self._trigger_update()
            return

        self._mode_switch_target = ColorMode.RGB
        try:
            if self._is_wl75:
                if not self._color_on:
                    LOGGER.debug("Activating WL75 RGB mode for effect")
                    self._mode = ColorMode.RGB
                    await self._switch_to_mode(MODE_RGB)
                    self._color_on = True
                    self._light_on = False
                    self._available = True

                effect_idx = self._find_effect_index(effect)
                await self._send_packet([CMD_WL75_MOODLIGHT_SCENE, effect_idx])
                await asyncio.sleep(EFFECT_DELAY)
                await self._request_status()
                return

            # Switch to RGB mode if not already active (effects require RGB mode)
            if not self._color_on:
                LOGGER.debug("Activating RGB mode for effect")
                self._mode = ColorMode.RGB
                await self._switch_to_mode(MODE_RGB)
                self._color_on = True
                self._light_on = False
                self._available = True

            await self._send_packet([CMD_EFFECT, self._find_effect_index(effect)])
            await asyncio.sleep(EFFECT_DELAY)
            # Push the optimistic state: the confirming status equals it and
            # would not count as a change (same as turn_off).
            await self._trigger_update()
            await self._request_status()
        finally:
            self._mode_switch_target = None

    @_serialized
    async def set_timer(self, minutes: int) -> None:
        """Set auto-off timer to specified duration.

        Timer works in both WHITE and RGB mode. Uses two commands:
        1. 0x33 MODE MINUTES - Set timer duration (slider value)
        2. 0x38 MODE - Toggle timer on

        Args:
            minutes: Timer duration in minutes (1-120)
        """
        if not 1 <= minutes <= 120:
            raise ValueError(f"Timer minutes must be between 1 and 120, got {minutes}")

        rgb = self._mode == ColorMode.RGB or (self._is_wl75 and self._color_on)
        LOGGER.info(
            "Setting timer to %d min for %s (%s)",
            minutes,
            self._mac,
            "RGB" if rgb else "white",
        )
        if self._is_wl75:
            if rgb:
                await self._send_packet([CMD_WL75_MOODLIGHT_TIMER_SWITCH, 1])
                await asyncio.sleep(COMMAND_DELAY)
                await self._send_packet([CMD_WL75_MOODLIGHT_TIMER_VALUE, minutes])
            else:
                await self._send_packet([CMD_WL75_LIGHT_TIMER_SWITCH, 1])
                await asyncio.sleep(COMMAND_DELAY)
                await self._send_packet([CMD_WL75_LIGHT_TIMER_VALUE, minutes])
        else:
            mode_byte = MODE_RGB if rgb else MODE_WHITE
            # First toggle timer on (0x38 MODE), then the duration (0x33 MODE MIN)
            await self._send_packet([CMD_TIMER_TOGGLE, mode_byte])
            await asyncio.sleep(COMMAND_DELAY)
            await self._send_packet([CMD_TIMER_VALUE, mode_byte, minutes])
        self._timer_active = True
        self._timer_minutes = minutes
        await self._trigger_update()
        await asyncio.sleep(COMMAND_DELAY)
        await self._request_status()

    @_serialized
    async def cancel_timer(self) -> None:
        """Cancel the auto-off timer (TL command format: 0x36 MODE)."""
        rgb = self._mode == ColorMode.RGB or (self._is_wl75 and self._color_on)
        LOGGER.info("Cancelling timer for %s", self._mac)
        if self._is_wl75:
            await self._send_packet(
                [
                    CMD_WL75_MOODLIGHT_TIMER_SWITCH
                    if rgb
                    else CMD_WL75_LIGHT_TIMER_SWITCH,
                    0,
                ]
            )
        else:
            await self._send_packet([CMD_TIMER_CANCEL, MODE_RGB if rgb else MODE_WHITE])
        self._timer_active = False
        self._timer_minutes = None
        await self._trigger_update()
        await asyncio.sleep(COMMAND_DELAY)
        await self._request_status()

    @_serialized
    async def turn_on(self) -> None:
        """Turn on the lamp.

        Uses the currently set color_mode to determine whether to activate
        white mode or RGB mode.
        """
        LOGGER.debug(
            "Turning on %s (mode=%s, is_on=%s)",
            self._mac,
            self._mode,
            self.is_on,
        )

        await self._ensure_connected()

        if self._is_wl75:
            if self._mode == ColorMode.WHITE:
                await self._switch_to_mode(MODE_WHITE)
                self._light_on = True
                self._color_on = False
            else:
                await self._switch_to_mode(MODE_RGB)
                self._color_on = True
                self._light_on = False
                if not self._available:
                    await asyncio.sleep(MODE_CHANGE_DELAY)
                    await self.set_effect(self._effect or "Off", _from_turn_on=True)
                    await asyncio.sleep(MODE_CHANGE_DELAY)
                    if self._rgb_color != (0, 0, 0):
                        await self.set_color(self._rgb_color, _from_turn_on=True)
                    await asyncio.sleep(MODE_CHANGE_DELAY)
                    if self._color_brightness:
                        await self.set_color_brightness(
                            self._color_brightness, _from_turn_on=True
                        )
            self._available = True
            await asyncio.sleep(MODE_CHANGE_DELAY)
            await self._request_status()
            return

        if self._mode == ColorMode.WHITE:
            await self._switch_to_mode(MODE_WHITE)
            self._light_on = True
            self._color_on = False
        else:
            await self._switch_to_mode(MODE_RGB)
            self._color_on = True
            self._light_on = False

            if not self._available:
                # First time turning on - restore previous settings
                await asyncio.sleep(MODE_CHANGE_DELAY)
                await self.set_effect(self._effect or "Off", _from_turn_on=True)
                await asyncio.sleep(MODE_CHANGE_DELAY)
                if self._rgb_color != (0, 0, 0):
                    await self.set_color(self._rgb_color, _from_turn_on=True)
                await asyncio.sleep(MODE_CHANGE_DELAY)
                if self._color_brightness:
                    await self.set_color_brightness(
                        self._color_brightness, _from_turn_on=True
                    )

        self._available = True
        await asyncio.sleep(MODE_CHANGE_DELAY)
        await self._request_status()

    @_serialized
    async def turn_off(self) -> None:
        """Turn off the lamp.

        Sends off commands for both white and RGB modes to ensure the device
        is fully turned off.
        """
        LOGGER.debug("Turning off %s", self._mac)
        if self._is_wl75:
            await self._send_packet([CMD_WL75_LIGHT_SWITCH, 0])
            await asyncio.sleep(0.1)
            await self._send_packet([CMD_WL75_MOODLIGHT_SWITCH, 0])
            self._light_on = False
            self._color_on = False
            await asyncio.sleep(TURN_OFF_DELAY)
            await self._request_status()
            return

        # The lit mode first: the second packet follows a full gap later
        modes = (MODE_RGB, MODE_WHITE) if self._color_on else (MODE_WHITE, MODE_RGB)
        for mode in modes:
            await self._send_packet([CMD_OFF, mode])
        self._light_on = False
        self._color_on = False
        self._lit_by_button = False
        # The off notification that follows matches this optimistic state, so
        # it is not seen as a change and would not refresh the entity.
        await self._trigger_update()
        await asyncio.sleep(TURN_OFF_DELAY)
        await self._request_status()

    @_serialized
    async def request_status(self) -> None:
        """Ask the lamp for its current state (for code outside this class)."""
        await self._request_status()

    async def _request_status(self) -> None:
        """Request status update from device.

        Requests status for both white and RGB modes to get complete state.
        """
        LOGGER.debug("Requesting status from %s", self._mac)
        await self._expect_status_reply()
        if self._is_wl75:
            await self._send_packet([CMD_WL75_LIGHT_STATUS])
            await asyncio.sleep(STATUS_DELAY)
            await self._send_packet([CMD_WL75_MOODLIGHT_STATUS])
            return

        await self._send_packet([CMD_STATUS, MODE_WHITE])
        await asyncio.sleep(STATUS_DELAY)
        await self._send_packet([CMD_STATUS, MODE_RGB])

    async def _expect_status_reply(self) -> None:
        """Count a status request; give up on the assumed state without replies.

        A frozen lamp still accepts the connection and every packet, but it
        neither lights up nor answers. Its assumed state would stay "on" for
        days. The next command then switches the mode again instead of relying
        on that state.
        """
        if (
            self._unanswered_status_requests >= MAX_UNANSWERED_STATUS_REQUESTS
            and not self._state_unconfirmed
        ):
            LOGGER.warning(
                "%s accepts commands but no longer reports its state, on/off is "
                "unknown. If it stays dark, unplug it for a minute",
                self._mac,
            )
            self._state_unconfirmed = True
            self._light_on = False
            self._color_on = False
            await self._trigger_update()
        self._unanswered_status_requests += 1

    def _status_reply_received(self) -> bool:
        """Note that the lamp reported its state; True if it was unknown."""
        was_unconfirmed = self._state_unconfirmed
        self._unanswered_status_requests = 0
        self._state_unconfirmed = False
        return was_unconfirmed

    def _handle_short_off(self) -> bool:
        """Handle the short "off" status (D0 FF) of the TL models.

        Returns:
            True if state changed and UI update is needed.
        """
        if self._lit_by_button:
            return False
        if self._mode_switch_target is not None:
            # May still describe the time before the running command
            return False
        self._off_replies += 1
        if self._off_replies < OFF_REPLIES_REQUIRED:
            return False
        return self._handle_device_off()

    async def _trigger_update(self) -> None:
        """Publish a state change: update therapy tracking, then Home Assistant.

        Every path that changes the light state ends here (status
        notifications, timer end, optimistic commands), so therapy tracking
        always follows the state the entities show.
        """
        self._reconcile_therapy()
        if self._idle_disconnect_handle is None:
            # Went dark without a command (timer, button)
            self._schedule_idle_disconnect()
        if self._update_callbacks:
            LOGGER.debug("Triggering HA update for %s", self._mac)
            for callback in self._update_callbacks:
                callback()

    def _handle_white_status(self, data: bytearray) -> bool:
        """Handle white mode status notification (version 1).

        Returns:
            True if state changed and UI update is needed.
        """
        changed = False
        new_light_on = data[9] == 1
        # Off keeps the last brightness (like the RGB branch): None made the
        # next set_white(None) start at 99 %.
        new_brightness = int(data[10] * 255 / 100) if new_light_on else self._brightness

        if self._light_on != new_light_on or self._brightness != new_brightness:
            changed = True

        self._light_on = new_light_on
        self._brightness = new_brightness
        if self._light_on:
            self._mode = ColorMode.WHITE

        # Parse timer state from notification (APK: data[11]=enabled, data[12]=minutes)
        if len(data) > 12:
            new_timer_active = data[11] == 1
            new_timer_minutes = data[12] if new_timer_active else None
            if (
                self._timer_active != new_timer_active
                or self._timer_minutes != new_timer_minutes
            ):
                self._timer_active = new_timer_active
                self._timer_minutes = new_timer_minutes
                changed = True

        LOGGER.debug(
            "White status: on=%s, brightness=%s, timer=%s/%s",
            self._light_on,
            self._brightness,
            self._timer_active,
            self._timer_minutes,
        )
        return changed

    def _handle_rgb_status(self, data: bytearray) -> bool:
        """Handle RGB mode status notification (version 2).

        Returns:
            True if state changed and UI update is needed.
        """
        changed = False
        new_color_on = data[9] == 1
        new_effect = self._effect
        new_color_brightness = self._color_brightness
        new_rgb = self._rgb_color

        if new_color_on:
            effect_idx = data[16]
            if effect_idx < len(self._supported_effects):
                new_effect = self._supported_effects[effect_idx]
            new_color_brightness = int(data[10] * 255 / 100)
            new_rgb = (data[13], data[14], data[15])

        if (
            self._color_on != new_color_on
            or self._effect != new_effect
            or self._color_brightness != new_color_brightness
            or self._rgb_color != new_rgb
        ):
            changed = True

        self._color_on = new_color_on
        self._effect = new_effect
        self._color_brightness = new_color_brightness
        self._rgb_color = new_rgb
        if self._color_on:
            self._mode = ColorMode.RGB

        # Parse timer state from notification (APK: data[11]=enabled, data[12]=minutes)
        if len(data) > 12:
            new_timer_active = data[11] == 1
            new_timer_minutes = data[12] if new_timer_active else None
            if (
                self._timer_active != new_timer_active
                or self._timer_minutes != new_timer_minutes
            ):
                self._timer_active = new_timer_active
                self._timer_minutes = new_timer_minutes
                changed = True

        LOGGER.debug(
            "RGB status: on=%s, brightness=%s, rgb=%s, effect=%s, timer=%s/%s",
            self._color_on,
            self._color_brightness,
            self._rgb_color,
            self._effect,
            self._timer_active,
            self._timer_minutes,
        )

        return changed

    def _resolve_therapy_person(self) -> str | None:
        """Resolve the active therapy person from this lamp's therapy_user select entity."""
        if self._hass is None:
            return None
        registry = er.async_get(self._hass)
        mac = format_mac(self.mac)
        unique = f"{mac}_therapy_user"
        entity_id = registry.async_get_entity_id("select", DOMAIN, unique)
        if entity_id is None:
            return None
        state = self._hass.states.get(entity_id)
        if state is None or state.state in (
            THERAPY_USER_UNKNOWN,
            STATE_UNAVAILABLE,
            STATE_UNKNOWN,
        ):
            return None
        return state.state

    def _emit_session_end(self, session: TherapySession | None) -> None:
        """Fire EVENT_THERAPY_SESSION for an already-ended session."""
        if session is None or session.end_time is None or self._hass is None:
            return
        registry = er.async_get(self._hass)
        light_entity_id = registry.async_get_entity_id(
            "light", DOMAIN, format_mac(self.mac)
        )
        self._hass.bus.async_fire(
            EVENT_THERAPY_SESSION,
            {
                "entry_id": self._entry.entry_id if self._entry else None,
                "lamp_name": self._device_name,
                "light_entity_id": light_entity_id,
                "person_id": session.person_id,
                "start_time": session.start_time.isoformat(),
                "end_time": session.end_time.isoformat(),
                "duration_minutes": round(session.duration_minutes, 1),
                "color_temp_kelvin": session.color_temp_kelvin,
                "brightness_pct": session.brightness_pct,
            },
        )

    def _end_therapy_and_emit(self) -> None:
        """End the active session and fire EVENT_THERAPY_SESSION if a session was ended."""
        session = self._therapy_tracker.end_session()
        self._emit_session_end(session)

    def _therapy_light(self) -> tuple[int, int] | None:
        """Return (kelvin, brightness %) if the lamp shines therapy light now.

        Therapy light is the native white (daylight) channel, or bright,
        balanced white from the RGB channel without an effect, both at
        THERAPY_MIN_BRIGHTNESS or more. Anything else returns None.
        """
        if (
            self._light_on
            and self._brightness is not None
            and self._brightness >= THERAPY_MIN_BRIGHTNESS
        ):
            return NATIVE_WHITE_KELVIN, round(self._brightness / 255 * 100)
        if (
            self._color_on
            and self._color_brightness is not None
            and self._color_brightness >= THERAPY_MIN_BRIGHTNESS
            and self._effect in (None, "Off")
        ):
            r, g, b = self._rgb_color
            if abs(r - g) < 50 and abs(g - b) < 50 and min(r, g, b) > 150:
                return NATIVE_WHITE_KELVIN, round(self._color_brightness / 255 * 100)
        return None

    def _reconcile_therapy(self) -> None:
        """Start, update, pause or end the therapy session to match the light.

        A session ends as soon as the light no longer qualifies, before the
        new values are taken over, so the minutes collected so far are kept.
        While the lamp is unavailable its state is unknown: the session is
        paused and continues if the lamp still shines therapy light after
        reconnecting within THERAPY_RESUME_WINDOW; otherwise it ends when
        the connection was lost.
        """
        tracker = self._therapy_tracker
        if not self._available:
            tracker.pause_session()
            return
        light = self._therapy_light()
        paused_for = tracker.paused_for
        if light is None or (
            paused_for is not None and paused_for > THERAPY_RESUME_WINDOW
        ):
            self._end_therapy_and_emit()
        if light is None:
            return
        kelvin, brightness_pct = light
        if tracker.has_active_session:
            tracker.resume_session()
            tracker.update_session(kelvin, brightness_pct)
            return
        ended = tracker.start_session(
            kelvin, brightness_pct, person_id=self._resolve_therapy_person()
        )
        self._emit_session_end(ended)

    def _handle_device_off(self) -> bool:
        """Handle device-off notification (version 255).

        Returns:
            True if state changed and UI update is needed.
        """
        changed = self._light_on or self._color_on
        self._light_on = False
        self._color_on = False
        LOGGER.debug("Device off notification")
        return changed

    async def _handle_power_button(self) -> None:
        """Follow a press of the lamp's own power button (TL models).

        The packet does not say whether the lamp went on or off, and the lamp
        answers status requests with D0 FF afterwards, lit or dark. The new
        state is therefore inferred from the old one. The button lights the
        native white LEDs.
        """
        self._last_seen = time.time()
        now = time.monotonic()
        if now - self._last_button_event < BUTTON_EVENT_DEDUPE_WINDOW:
            LOGGER.debug("Ignoring repeated power button event from %s", self._mac)
            return
        self._last_button_event = now
        if self._state_unconfirmed:
            # Toggling an unknown state gives an unknown state
            return

        if self._light_on or self._color_on:
            LOGGER.info("%s was switched off at the lamp", self._device_name)
            self._light_on = False
            self._color_on = False
            self._lit_by_button = False
            self._timer_active = False
            self._timer_minutes = None
            await self._trigger_update()
            # Whoever switches the lamp off at the lamp wants it dark: what
            # still runs here would keep sending commands to it
            self.stop_therapy_session()
            if self._sunrise_simulation is not None:
                await self._sunrise_simulation.stop()
            return

        LOGGER.info("%s was switched on at the lamp", self._device_name)
        self._light_on = True
        self._lit_by_button = True
        self._mode = ColorMode.WHITE
        await self._trigger_update()

    async def _dispatch_command_response(self, resp_cmd: int, data: bytearray) -> bool:
        """Dispatch special command responses (timer end, permission, settings, WL90).

        Returns:
            True if the notification was fully handled and no further processing needed.
        """
        if resp_cmd == RESP_POWER_BUTTON and not self._is_wl:
            await self._handle_power_button()
            return True

        # Timer end notifications (from APK: 0xEB=light, 0xEC=moonlight)
        if resp_cmd in (RESP_LIGHT_TIMER_END, RESP_MOONLIGHT_TIMER_END):
            timer_type = "light" if resp_cmd == RESP_LIGHT_TIMER_END else "moonlight"
            result = data[8] if len(data) > 8 else 0
            LOGGER.info(
                "Timer end notification from %s: type=%s, result=%d (1=off, 2=cancelled)",
                self._mac,
                timer_type,
                result,
            )
            self._timer_active = False
            self._timer_minutes = None
            self._last_seen = time.time()
            if result == 1:
                self._light_on = False
                self._color_on = False
            self.emit_lamp_event(
                EVENT_TYPE_TIMER_FINISHED
                if result == 1
                else EVENT_TYPE_TIMER_CANCELLED,
                {"timer": timer_type},
            )
            await self._trigger_update()
            return True

        # Device permission response (from APK: 0xF0)
        if resp_cmd == RESP_DEVICE_PERMISSION:
            permission_value = data[8] if len(data) > 8 else 0
            self._device_permission_granted = permission_value == 2
            if self._device_permission_granted:
                LOGGER.debug("Device permission granted on %s", self._mac)
            else:
                LOGGER.warning(
                    "Device permission DENIED on %s (value=%d). "
                    "Another device may be controlling the lamp.",
                    self._mac,
                    permission_value,
                )
            self._last_seen = time.time()
            return True

        # Settings responses (from APK: 0xE2=read, 0xF2=write confirm)
        if resp_cmd in (RESP_SETTINGS_FROM_DEVICE, RESP_SETTINGS_SYNC):
            self._handle_settings_notification(data)
            return True

        # WL90-specific responses (radio, alarm, music)
        if self._wl90 is not None and self._wl90.handle_notification(resp_cmd, data):
            self._last_seen = time.time()
            await self._trigger_update()
            return True

        return False

    def _is_mode_switch_filtered(self, version: int) -> bool:
        """Check if a notification should be filtered during mode switch.

        Returns:
            True if the notification should be discarded as stale.
        """
        if self._mode_switch_target is None:
            return False

        if (
            self._mode_switch_target == ColorMode.WHITE
            and version == 2  # RGB notification contradicts WHITE target
        ):
            LOGGER.debug(
                "Filtering stale RGB notification (version=%d) during WHITE mode switch",
                version,
            )
            self._last_seen = time.time()
            self._filtered_during_switch = True
            return True
        if (
            self._mode_switch_target == ColorMode.RGB
            and version == 1  # White notification contradicts RGB target
        ):
            LOGGER.debug(
                "Filtering stale white notification (version=%d) during RGB mode switch",
                version,
            )
            self._last_seen = time.time()
            self._filtered_during_switch = True
            return True
        return False

    async def _handle_wl75_notification(  # noqa: C901, PLR0911, PLR0912, PLR0915
        self, data: bytearray
    ) -> None:
        """Handle BLE notification for WL75 (Protocol 2).

        Packet format: [0xFE, 0xEF, plen, *payload, checksum]
        where plen = len(payload) + 1, checksum = plen ^ payload[0] ^ ...
        """
        if len(data) < 4:
            LOGGER.debug("WL75 short notification (%d bytes), ignoring", len(data))
            return

        if data[0] != 0xFE or data[1] != 0xEF:
            LOGGER.debug("WL75 invalid packet header: %s", data[:2].hex())
            return

        plen = data[2]
        expected_len = plen + 3
        if len(data) < expected_len:
            LOGGER.debug("WL75 short payload (%d < %d)", len(data), expected_len)
            return

        payload = bytearray(data[3 : 3 + plen - 1])
        received_checksum = data[3 + plen - 1]
        calc_checksum = plen
        for b in payload:
            calc_checksum ^= b

        if calc_checksum != received_checksum:
            LOGGER.warning(
                "WL75 checksum mismatch on %s: calc 0x%02X != recv 0x%02X",
                self._mac,
                calc_checksum,
                received_checksum,
            )
            return

        if not payload:
            return

        self._last_seen = time.time()
        self._heartbeat_count += 1
        resp_cmd = payload[0]

        # White light status
        if resp_cmd == RESP_WL75_LIGHT_STATUS:
            if len(payload) >= 5:
                is_enabled = payload[1] == 1
                brightness_pct = payload[2]
                timer_enabled = payload[3] == 1
                timer_min = payload[4]

                white_brightness = int(max(0, min(100, brightness_pct)) / 100 * 255)
                self._timer_active = timer_enabled
                self._timer_minutes = timer_min if timer_enabled else 0

                if is_enabled:
                    self._light_on = True
                    self._color_on = False
                    self._mode = ColorMode.WHITE
                    # Off keeps the last brightness, like the TL white status
                    self._brightness = white_brightness
                else:
                    self._light_on = False
                if not self._available:
                    self._available = True
                await self._trigger_update()
            return

        # Mood light status
        if resp_cmd == RESP_WL75_MOODLIGHT_STATUS:
            if len(payload) >= 9:
                is_enabled = payload[1] in (1, 0xFF)
                brightness_pct = payload[2] if payload[1] != 0xFF else 100
                timer_enabled = payload[3] == 1
                timer_min = payload[4]
                r = payload[5]
                g = payload[6]
                b = payload[7]
                scene = payload[8]

                self._color_brightness = int(
                    max(0, min(100, brightness_pct)) / 100 * 255
                )
                self._rgb_color = (r, g, b)
                if 0 <= scene < len(SUPPORTED_EFFECTS):
                    self._effect = SUPPORTED_EFFECTS[scene]
                else:
                    self._effect = "Off"

                self._timer_active = timer_enabled
                self._timer_minutes = timer_min if timer_enabled else 0

                if is_enabled:
                    self._color_on = True
                    self._light_on = False
                    self._mode = ColorMode.RGB
                else:
                    self._color_on = False
                if not self._available:
                    self._available = True
                await self._trigger_update()
            return

        # Timer expired
        if resp_cmd == RESP_WL75_TIMER_END:
            if len(payload) > 1:
                timer_type = payload[1]
                LOGGER.info("WL75 timer ended: type=%d on %s", timer_type, self._mac)
                if timer_type in (2, 3):
                    self._light_on = False
                    self._color_on = False
                    self._timer_active = False
                    self._timer_minutes = 0
                    self.emit_lamp_event(
                        EVENT_TYPE_TIMER_FINISHED,
                        {"timer": "light" if timer_type == 2 else "moonlight"},
                    )
                elif timer_type == 1 and self._wl90:
                    self._wl90.radio.sleep_timer_on = False
                    self._wl90.radio.sleep_timer_minutes = 0
                    self.emit_lamp_event(
                        EVENT_TYPE_SLEEP_TIMER_FINISHED, {"timer": "radio"}
                    )
            await self._trigger_update()
            return

        # Permission response
        if resp_cmd == RESP_WL75_PERMISSION:
            self._device_permission_granted = len(payload) > 1 and payload[1] == 0x75
            if self._device_permission_granted:
                LOGGER.debug("WL75 device permission granted on %s", self._mac)
            else:
                LOGGER.warning("WL75 device permission DENIED on %s", self._mac)
            return

        # Settings response
        if resp_cmd == RESP_WL75_SETTINGS:
            if len(payload) >= 5:
                self._display_setting = payload[1]
                self._date_format = payload[2]
                self._time_format = payload[3]
                self._feedback_enabled = payload[4] == 0
                self._settings_read.set()
                await self._trigger_update()
            return

        # Radio & Alarm responses delegated to controller
        if self._wl90 is not None and self._wl90.handle_notification(resp_cmd, payload):
            if not self._available:
                self._available = True
            await self._trigger_update()
            return

        # White / Mood light ACK responses
        if resp_cmd in (
            RESP_WL75_LIGHT_SWITCH,
            RESP_WL75_LIGHT_BRIGHTNESS,
            RESP_WL75_MOODLIGHT_SWITCH,
            RESP_WL75_MOODLIGHT_BRIGHTNESS,
            RESP_WL75_MOODLIGHT_COLOR,
            RESP_WL75_MOODLIGHT_SCENE,
            RESP_WL75_UPDATE_SETTINGS,
            RESP_WL75_UPDATE_TIME,
        ):
            LOGGER.debug("WL75 ACK response 0x%02X on %s", resp_cmd, self._mac)
            return

        LOGGER.debug("WL75 unhandled response 0x%02X on %s", resp_cmd, self._mac)

    async def _handle_notification(
        self, characteristic: BleakGATTCharacteristic, data: bytearray
    ) -> None:
        """Handle BLE notification from device.

        Dispatches to sub-handlers based on packet type:
        - Command responses (timer end, permission, settings, WL90)
        - Heartbeat/ACK packets
        - Status updates (white, RGB, device off, shutdown)
        """
        hex_str = data.hex()
        LOGGER.debug("Notification from %s: %s", self._mac, hex_str)

        if self._is_wl75:
            self._last_raw_notification = hex_str
            was_unconfirmed = self._status_reply_received()
            await self._handle_wl75_notification(data)
            if was_unconfirmed:
                await self._trigger_update()
            return

        if not is_valid_tl_frame(data):
            # A fragment or a corrupted frame: reading it would set wrong state
            LOGGER.debug("Ignoring malformed notification from %s", self._mac)
            return
        self._last_raw_notification = hex_str

        # Dispatch special command responses first
        if await self._dispatch_command_response(data[7], data):
            return

        # Check payload length for heartbeat/ACK packets
        payload_len = data[6]
        if payload_len < 0x08:
            LOGGER.debug(
                "Short payload (%d bytes), likely ACK/heartbeat - not updating state",
                payload_len,
            )
            self._last_seen = time.time()
            self._heartbeat_count += 1
            if data[7] == RESP_STATUS and data[8] == 0xFF:
                self._status_reply_received()
                self._handle_short_off()
            if not self._available:
                self._available = True
            await self._trigger_update()
            return

        # Version-based status dispatch
        version = data[8]
        self._last_notification_version = version
        self._off_replies = 0
        self._lit_by_button = False
        was_unconfirmed = self._status_reply_received()

        if self._is_mode_switch_filtered(version):
            return

        # Shutdown must be handled here (async disconnect)
        if version == 0:
            LOGGER.debug("Device shutting down")
            self._handle_device_off()
            await self.disconnect()
            return

        trigger_update = (
            self._dispatch_version_status(version, data, hex_str) or was_unconfirmed
        )

        if not self._available:
            self._available = True
            trigger_update = True

        if trigger_update:
            await self._trigger_update()

    def _dispatch_version_status(
        self, version: int, data: bytearray, hex_str: str
    ) -> bool:
        """Dispatch version-based status notifications.

        Returns:
            True if state changed and UI update is needed.
        """
        if version == 1:
            return self._handle_white_status(data)
        if version == 2:
            return self._handle_rgb_status(data)
        if version == 255:
            return self._handle_device_off()
        # Unknown version - store for reverse engineering
        self._last_unknown_notification = hex_str
        LOGGER.warning(
            "Unknown notification version %d from %s: hex=%s len=%d bytes=[%s]",
            version,
            self._mac,
            hex_str,
            len(data),
            ", ".join(f"0x{b:02x}" for b in data),
        )
        if not self._available:
            self._available = True
        return True

    def _handle_settings_notification(self, data: bytearray) -> None:
        """Handle a settings response notification.

        Settings response format (from APK reverse engineering):
        - data[8]: display setting
        - data[9]: date format
        - data[10]: time format
        - data[11]: feedback (inverted: 0=enabled, 1=disabled)
        - data[12]: fade (inverted: 0=enabled, 1=disabled)

        Args:
            data: Raw notification bytes
        """
        if len(data) < 13:
            LOGGER.debug("Settings notification too short (%d bytes)", len(data))
            return

        self._display_setting = data[8]
        self._date_format = data[9]
        self._time_format = data[10]
        # APK inverts feedback/fade: 0 means ON, 1 means OFF
        self._feedback_enabled = data[11] == 0
        self._fade_enabled = data[12] == 0
        self._settings_read.set()

        LOGGER.info(
            "Settings from %s: display=%d, date_fmt=%d, time_fmt=%d, "
            "feedback=%s, fade=%s",
            self._mac,
            self._display_setting,
            self._date_format,
            self._time_format,
            self._feedback_enabled,
            self._fade_enabled,
        )

        self._last_seen = time.time()
        self._safe_create_task(self._trigger_update(), "beurer_settings_update")

    def _fresh_ble_device(self) -> BLEDevice:
        """Return the lamp's current BLEDevice from a connectable scanner.

        Home Assistant's Bluetooth client picks the connection path itself
        (signal, free slots, recent failures), using only the address.
        """
        if self._hass is not None and (
            device := bluetooth.async_ble_device_from_address(
                self._hass, self._mac, connectable=True
            )
        ):
            self._ble_device = device
        return self._ble_device

    def _seen_by_connectable_scanner(self) -> bool:
        """Return True if a scanner that can connect currently sees the lamp."""
        return (
            self._hass is not None
            and bluetooth.async_ble_device_from_address(
                self._hass, self._mac, connectable=True
            )
            is not None
        )

    def check_visible(self) -> bool:
        """Mark the lamp as seen if a scanner that can connect sees it.

        Home Assistant reports an advertisement only when its content changes,
        and the lamp always sends the same one. If a scanner that cannot connect
        (e.g. a Shelly) hears it first after a restart, the advertisement
        callback may never run although the lamp is in range.
        """
        if not self._seen_by_connectable_scanner():
            return False
        self.mark_seen()
        return True

    async def _setup_after_connect(self) -> bool:  # noqa: PLR0912, PLR0915
        """Set up characteristics, notifications, and initial state after GATT connect.

        Returns:
            True if setup succeeded, False if characteristics not found.
        """
        if self._client is None:
            return False

        # Find characteristics
        self._write_uuid = None
        self._read_uuid = None
        for service in self._client.services:
            for char in service.characteristics:
                if char.uuid == WRITE_CHARACTERISTIC_UUID:
                    self._write_uuid = char.uuid
                if char.uuid == READ_CHARACTERISTIC_UUID:
                    self._read_uuid = char.uuid

        if not self._read_uuid or not self._write_uuid:
            LOGGER.error(
                "Required characteristics not found on %s (read: %s, write: %s)",
                self._mac,
                self._read_uuid,
                self._write_uuid,
            )
            await self.disconnect()
            return False

        # TL100 firmware is not immediately GATT-ready after the BLE link
        # comes up. Subscribing too early triggers a peripheral-initiated
        # disconnect ("changed connection status while waiting for
        # BluetoothGATTNotifyResponse"). The official LightUp app waits
        # before issuing the first GATT op; mirror that with a short
        # settle delay, plus a single retry against the same transient.
        await asyncio.sleep(POST_CONNECT_SETTLE)

        # Local non-Optional bindings so mypy stays narrowed inside the
        # closure (the wider checks above already guarantee both values).
        client = self._client
        assert client is not None  # noqa: S101 - already guarded above
        assert self._read_uuid is not None  # noqa: S101 - already guarded above
        read_uuid = self._read_uuid

        async def _do_start_notify() -> None:
            await client.start_notify(
                read_uuid,
                self._handle_notification,
                bluez={"use_start_notify": True},
            )

        try:
            await _do_start_notify()
        except BleakError as err:
            if _is_transient_gatt_error(err):
                LOGGER.info(
                    "Beurer %s aborted GATT subscribe; retrying after settle",
                    self._mac,
                )
                await asyncio.sleep(POST_CONNECT_SETTLE)
                await _do_start_notify()
            else:
                raise

        # Initial device setup sequence
        if self._is_wl75:
            await self._send_packet([CMD_WL75_PERMISSION, 0x75])
            await asyncio.sleep(STATUS_DELAY)
            await self.query_settings()
            await asyncio.sleep(STATUS_DELAY)
            await self.sync_time()
            await asyncio.sleep(STATUS_DELAY)
            await self._request_status()
            if self._wl90 is not None:
                await self._query_wl75_state()
        else:
            await self._send_packet([CMD_DEVICE_PERMISSION])
            await asyncio.sleep(STATUS_DELAY)
            await self._request_status()
            await asyncio.sleep(STATUS_DELAY)
            await self.sync_time()

            if self._feedback_enabled is None:
                await asyncio.sleep(STATUS_DELAY)
                await self._send_packet([CMD_SETTINGS_READ])

            if self._wl90 is not None:
                await self._query_wl90_state()

        if not self._available:
            self._available = True
            await self._trigger_update()

        return True

    async def _query_wl75_state(self) -> None:
        """Query WL75-specific state (alarms, radio)."""
        await asyncio.sleep(STATUS_DELAY)
        for slot_id in (1, 2):
            await self._send_packet([CMD_WL75_ALARM_READ, slot_id])
            await asyncio.sleep(STATUS_DELAY)
        if self._wl90 is not None:
            await self._wl90.query_radio_status()

    async def _query_wl90_state(self) -> None:
        """Query WL90-specific state (alarms, radio, music)."""
        await asyncio.sleep(STATUS_DELAY)
        for slot_byte in (0x01, 0x07, 0x03):
            await self._send_packet([CMD_ALARM_SYNC, slot_byte])
            await asyncio.sleep(STATUS_DELAY)
        await self._send_packet([CMD_RADIO_SYNC_STATUS])
        await asyncio.sleep(STATUS_DELAY)
        await self._send_packet([CMD_MUSIC_QUERY])

    async def connect(self) -> bool:
        """Connect to the device, one attempt at a time.

        Runs under the command lock: a command or poll arriving during a
        reconnect must neither open a second connection (an orphaned client
        holds a proxy slot) nor interleave with the setup packets.
        """
        if self._closing:
            # Unloaded: a late command must not open a connection that nothing
            # owns anymore (it would hold a proxy slot until HA restarts).
            LOGGER.debug("Not connecting to %s: entry unloaded", self._device_name)
            return False
        async with self._command_lock.hold():
            if self._in_connect:
                # Re-entered from this connect's own setup packets
                return self.is_connected
            self._in_connect = True
            try:
                return await self._connect()
            finally:
                self._in_connect = False

    async def _connect(self) -> bool:
        """Connect to the device using Home Assistant's Bluetooth stack.

        Preferentially selects GATT-capable adapters (ESPHome Proxies,
        local Bluetooth) over passive-only scanners (Shelly devices).
        """
        try:
            if self._client is not None and self._client.is_connected:
                LOGGER.debug("Already connected to %s", self._mac)
                return True

            LOGGER.info(
                "Connecting to %s (device: %s, RSSI: %s dBm)",
                self._mac,
                getattr(self._ble_device, "name", "Unknown")
                if self._ble_device
                else "None",
                self._rssi or "unknown",
            )
            _connect_start = time.time()
            self._client = await establish_connection(
                BleakClientWithServiceCache,
                self._fresh_ble_device(),
                self._mac,
                disconnected_callback=self._on_disconnect,
                max_attempts=5,
                ble_device_callback=self._fresh_ble_device,
            )

            LOGGER.info(
                "Connected to %s successfully in %.1fs (RSSI: %s dBm)",
                self._mac,
                time.time() - _connect_start,
                self._rssi or "unknown",
            )

            self._link_released = False
            if not await self._setup_after_connect():
                return False

            self._reconnect_backoff = RECONNECT_INITIAL_BACKOFF
            if self._link_lost:
                self._link_lost = False
                self._reconnect_count += 1
                self._signal_health.record_reconnect(time.time())
                self._update_signal_issue()
            self._connection_start_time = time.time()
            # Reset stale-data timer: a fresh connection means the previous
            # _last_seen (possibly hours old) must not trigger the watchdog.
            self._last_seen = time.time()
            self._start_watchdog()
        except BleakNotFoundError as err:
            LOGGER.warning(
                "Beurer %s not in range or not advertising: %s (Bluetooth: %s)",
                self._mac,
                err,
                self.reachability(),
            )
            self._clear_adapter_full_issue()
        except BleakOutOfConnectionSlotsError as err:
            if self._seen_by_connectable_scanner():
                LOGGER.error(
                    "BLE adapter at connection-slot capacity for %s: %s (Bluetooth: %s)",
                    self._mac,
                    err,
                    self.reachability(),
                )
                self._raise_adapter_full_issue()
            else:
                # Home Assistant raises the same error when no scanner that can
                # connect sees the lamp (switched off, out of range). Free slots
                # would not help, so no "adapter at capacity" repair.
                LOGGER.warning(
                    "Beurer %s not in range or not advertising: %s (Bluetooth: %s)",
                    self._mac,
                    err,
                    self.reachability(),
                )
                self._clear_adapter_full_issue()
        except BleakAbortedError as err:
            LOGGER.warning(
                "Connection to %s aborted by device or adapter: %s (Bluetooth: %s)",
                self._mac,
                err,
                self.reachability(),
            )
            self._clear_adapter_full_issue()
        except BleakConnectionError as err:
            LOGGER.error(
                "Connection to %s failed: %s (Bluetooth: %s)",
                self._mac,
                err,
                self.reachability(),
            )
            self._clear_adapter_full_issue()
        except (BleakError, TimeoutError, OSError, BeurerError) as err:
            # Known-transient ESPHome failures are logged at WARNING so they
            # do not raise a UI alert; the auto-reconnect path picks the
            # connection up on the next attempt.
            transient = _is_transient_gatt_error(err)
            level_log = LOGGER.warning if transient else LOGGER.error
            level_log(
                "%s connecting to %s: %s (type: %s, Bluetooth: %s)",
                "Transient error" if transient else "Error",
                self._mac,
                err,
                type(err).__name__,
                self.reachability(),
            )
        else:
            self._clear_adapter_full_issue()
            return True

        await self.disconnect()
        return False

    def _weak_connection_issue_id(self) -> str:
        """Return repair issue id for a weak or unstable connection."""
        return f"weak_connection_{self._mac.replace(':', '').lower()}"

    def _device_display_name(self) -> str:
        """Return the lamp's name from the device registry, else its MAC."""
        if self._hass is not None and self._entry is not None:
            device = dr.async_get(self._hass).async_get_device_by_identifier(
                (DOMAIN, format_mac(self._mac)), self._entry.entry_id
            )
            if device is not None and (device.name_by_user or device.name):
                return str(device.name_by_user or device.name)
        return self._mac

    def _update_signal_issue(self) -> None:
        """Raise, update or clear the weak-connection repair issue."""
        if self._hass is None:
            return
        now = time.time()
        problem = self._signal_health.problem(now)
        if problem == self._signal_issue_problem:
            return
        self._signal_issue_problem = problem
        issue_id = self._weak_connection_issue_id()
        if problem is None:
            LOGGER.info("Bluetooth link to %s is stable again", self._mac)
            ir.async_delete_issue(self._hass, DOMAIN, issue_id)
            return
        LOGGER.warning("Bluetooth link to %s is unstable: %s", self._mac, problem)
        rssi = self._signal_health.last_rssi
        ir.async_create_issue(
            self._hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=(
                "weak_signal"
                if problem == PROBLEM_WEAK_SIGNAL
                else "frequent_reconnects"
            ),
            translation_placeholders={
                "name": self._device_display_name(),
                "rssi": str(rssi) if rssi is not None else "?",
                "reconnects": str(self._signal_health.reconnects_in_window(now)),
            },
        )

    def _adapter_full_issue_id(self) -> str:
        """Return repair issue id for adapter-full state for this device."""
        return f"adapter_full_{self._mac.replace(':', '').lower()}"

    def reachability(self) -> str:
        """Explain which Bluetooth paths can reach the lamp (for logs and issues).

        Home Assistant lists the scanners that see the lamp, whether they can
        connect, their free slots and recent failures. Only for display.
        """
        if self._hass is None:
            return "unknown"
        return bluetooth.async_address_reachability_diagnostics(
            self._hass, self._mac, BluetoothReachabilityIntent.CONNECTION
        )

    def _raise_adapter_full_issue(self) -> None:
        """Create a repair issue when the BLE adapter is out of slots."""
        if not self._hass:
            return
        placeholders = {"mac": self._mac, "reachability": self.reachability()}
        issue_data: dict[str, str | int | float | None] = {**placeholders}
        ir.async_create_issue(
            self._hass,
            DOMAIN,
            self._adapter_full_issue_id(),
            # The fix flow's dialog shows the same placeholders
            data=issue_data,
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key="adapter_full",
            translation_placeholders=placeholders,
        )

    def _clear_adapter_full_issue(self) -> None:
        """Delete the adapter-full repair issue if present."""
        if not self._hass:
            return
        ir.async_delete_issue(self._hass, DOMAIN, self._adapter_full_issue_id())

    @_serialized
    async def update(self) -> None:
        """Poll the device state; an unreachable lamp is not an error here."""
        LOGGER.debug("Update called for %s", self._mac)
        if self._link_released:
            LOGGER.debug("Not polling %s: link released", self._mac)
            return
        if not self.is_connected and not await self.connect():
            # connect() already logged the reason at the right level
            LOGGER.debug("Could not connect to %s for update", self._mac)
            return
        try:
            await self._request_status()
        except BeurerError as err:
            # _write already tore the dead link down; the next poll reconnects
            LOGGER.debug("Status request to %s failed: %s", self._mac, err)

    @property
    def therapy_session_running(self) -> bool:
        """Return True while a one-click therapy session runs."""
        return (
            self._therapy_session_task is not None
            and not self._therapy_session_task.done()
        )

    def stop_therapy_session(self) -> None:
        """Stop watching a one-click therapy session (the light stays as is)."""
        if self.therapy_session_running and self._therapy_session_task:
            self._therapy_session_task.cancel()
        self._therapy_session_task = None

    async def start_therapy_session(self) -> None:
        """Full daylight until today's goal is reached, then turn off.

        If the goal is already reached, the session lasts one full goal.
        Changing the light (off, color, effect, dimming below therapy level)
        ends the session without turning the lamp off.
        """
        self.stop_therapy_session()
        tracker = self._therapy_tracker
        remaining = tracker.daily_goal_minutes - tracker.today_minutes
        minutes = remaining if remaining >= 1 else tracker.daily_goal_minutes
        await self.set_white(255)
        LOGGER.info("Therapy session on %s for %.0f min", self._mac, minutes)
        self._therapy_session_task = self._safe_create_task(
            self._run_therapy_session(minutes * 60),
            f"beurer_therapy_session_{self._mac}",
        )

    async def _run_therapy_session(self, seconds: float) -> None:
        """Turn the lamp off when the session time is over."""
        loop = asyncio.get_running_loop()
        end = loop.time() + seconds
        while (left := end - loop.time()) > 0:
            await asyncio.sleep(min(THERAPY_SESSION_CHECK_SECONDS, left))
            if (
                not self.is_on
                or self.color_mode != ColorMode.WHITE
                or (self.white_brightness or 0) < THERAPY_MIN_BRIGHTNESS
            ):
                LOGGER.debug("Therapy session on %s ended by a change", self._mac)
                return
        LOGGER.info("Therapy session on %s finished, turning off", self._mac)
        await self.turn_off()
        self.emit_lamp_event(EVENT_TYPE_THERAPY_SESSION_FINISHED)

    async def shutdown(self) -> None:
        """Disconnect for good (config entry unload): no reconnect afterwards.

        Everything that could still send a command stops here: a sunrise or
        sunset left running would otherwise keep reconnecting from this
        discarded instance while the reloaded entry has its own connection.
        """
        self._closing = True
        self._cancel_idle_disconnect()
        self.stop_therapy_session()
        if self._sunrise_simulation is not None:
            await self._sunrise_simulation.stop()
        if self._hass is not None and self._signal_issue_problem is not None:
            ir.async_delete_issue(self._hass, DOMAIN, self._weak_connection_issue_id())
            self._signal_issue_problem = None
        await self.disconnect()

    async def disconnect(self) -> None:
        """Disconnect from the device and reset connection state."""
        LOGGER.debug("Disconnecting from %s", self._mac)

        # Stop the connection watchdog
        self._stop_watchdog()

        if self._client is not None and self._client.is_connected:
            try:
                if self._read_uuid:
                    await self._client.stop_notify(self._read_uuid)
            except BleakError as err:
                LOGGER.debug("BleakError stopping notifications: %s", err)
            except TimeoutError as err:
                LOGGER.debug("Timeout stopping notifications: %s", err)
            except OSError as err:
                LOGGER.debug("OS error stopping notifications: %s", err)

            try:
                await self._client.disconnect()
                LOGGER.info("Disconnected from %s", self._mac)
            except BleakError as err:
                LOGGER.debug("BleakError during disconnect: %s", err)
            except TimeoutError as err:
                LOGGER.debug("Timeout during disconnect: %s", err)
            except OSError as err:
                LOGGER.debug("OS error during disconnect: %s", err)

        self._reset_connection_state()
