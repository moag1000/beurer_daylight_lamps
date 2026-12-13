"""Tests for therapy hub aggregation and session event."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.util import dt as dt_util

from custom_components.beurer_daylight_lamps.const import (
    EVENT_THERAPY_SESSION,
)
from custom_components.beurer_daylight_lamps.therapy import (
    TherapySession,
    TherapyTracker,
    start_of_local_week,
)
from tests.tl_frames import as_tl_frame


def _make_beurer_instance(
    mac: str = "AA:BB:CC:DD:EE:FF",
    hass: MagicMock | None = None,
) -> BeurerInstance:  # noqa: F821
    """Construct a BeurerInstance with BleakClient mocked out."""
    from custom_components.beurer_daylight_lamps.beurer_daylight_lamps import (
        BeurerInstance,
    )

    device = MagicMock()
    device.address = mac
    device.name = "TL100"
    device.rssi = -60
    return BeurerInstance(device, rssi=-60, hass=hass)


def _make_mock_hass() -> MagicMock:
    """Create a mock hass with a recording bus."""
    hass = MagicMock()
    hass.bus = MagicMock()
    hass.bus.async_fire = MagicMock()
    return hass


@pytest.fixture(autouse=True)
def mock_bleak():
    """Suppress BleakClient for all tests in this module."""
    with patch(
        "custom_components.beurer_daylight_lamps.beurer_daylight_lamps.BleakClient"
    ):
        yield


class TestEventFiredOnSessionEnd:
    """Ending an active therapy session fires EVENT_THERAPY_SESSION."""

    def test_event_fired_on_session_end(self) -> None:
        """Ending an active therapy session fires EVENT_THERAPY_SESSION with the full payload."""
        mock_hass = _make_mock_hass()
        instance = _make_beurer_instance(hass=mock_hass)

        # Set entry and device_name on the instance
        mock_entry = MagicMock()
        mock_entry.entry_id = "test_entry_id_123"
        instance._entry = mock_entry
        instance._device_name = "Test Lamp"

        # Manually start a session and backdate start_time so duration >= 1 min
        from custom_components.beurer_daylight_lamps.therapy import TherapyTracker

        instance._therapy_tracker = TherapyTracker()
        instance._therapy_tracker.start_session(5300, 100, person_id="person.michael")
        # Backdate the start_time by 10 minutes
        session = instance._therapy_tracker._current_session
        session.start_time = datetime.now(UTC) - timedelta(minutes=10)

        # Trigger session end via _end_therapy_and_emit
        instance._end_therapy_and_emit()

        # Assert the event was fired exactly once
        mock_hass.bus.async_fire.assert_called_once()
        event_name, payload = mock_hass.bus.async_fire.call_args[0]
        assert event_name == EVENT_THERAPY_SESSION

        # Verify all 8 required keys are present
        assert payload["entry_id"] == "test_entry_id_123"
        assert payload["lamp_name"] == "Test Lamp"
        assert payload["person_id"] == "person.michael"
        assert "start_time" in payload
        assert "end_time" in payload
        assert payload["duration_minutes"] >= 1.0
        assert payload["color_temp_kelvin"] == 5300
        assert payload["brightness_pct"] == 100

    def test_event_payload_start_end_are_iso_strings(self) -> None:
        """start_time and end_time in the payload are ISO-format strings."""
        mock_hass = _make_mock_hass()
        instance = _make_beurer_instance(hass=mock_hass)
        mock_entry = MagicMock()
        mock_entry.entry_id = "entry_abc"
        instance._entry = mock_entry
        instance._device_name = "Lamp"

        from custom_components.beurer_daylight_lamps.therapy import TherapyTracker

        instance._therapy_tracker = TherapyTracker()
        instance._therapy_tracker.start_session(5300, 90, person_id=None)
        session = instance._therapy_tracker._current_session
        session.start_time = datetime.now(UTC) - timedelta(minutes=5)

        instance._end_therapy_and_emit()

        _, payload = mock_hass.bus.async_fire.call_args[0]
        # Should be parseable ISO strings
        datetime.fromisoformat(payload["start_time"])
        datetime.fromisoformat(payload["end_time"])

    def test_event_fired_via_reconcile_when_light_off(self) -> None:
        """_reconcile_therapy ending a session fires the event when the light is off."""
        mock_hass = _make_mock_hass()
        instance = _make_beurer_instance(hass=mock_hass)
        mock_entry = MagicMock()
        mock_entry.entry_id = "entry_xyz"
        instance._entry = mock_entry
        instance._device_name = "Color Lamp"

        from custom_components.beurer_daylight_lamps.therapy import TherapyTracker

        instance._therapy_tracker = TherapyTracker()
        instance._therapy_tracker.start_session(5300, 100, person_id="person.anna")
        session = instance._therapy_tracker._current_session
        session.start_time = datetime.now(UTC) - timedelta(minutes=3)

        # Lamp is available and off: no therapy light any more
        instance._available = True
        instance._color_on = False
        instance._light_on = False

        with patch.object(instance, "_resolve_therapy_person", return_value=None):
            instance._reconcile_therapy()

        mock_hass.bus.async_fire.assert_called_once()
        event_name, payload = mock_hass.bus.async_fire.call_args[0]
        assert event_name == EVENT_THERAPY_SESSION
        assert payload["person_id"] == "person.anna"

    async def test_event_fired_via_device_off_notification(self) -> None:
        """A device-off notification fires EVENT_THERAPY_SESSION for the session."""
        mock_hass = _make_mock_hass()
        instance = _make_beurer_instance(hass=mock_hass)
        mock_entry = MagicMock()
        mock_entry.entry_id = "entry_off"
        instance._entry = mock_entry
        instance._device_name = "Off Lamp"

        from custom_components.beurer_daylight_lamps.therapy import TherapyTracker

        instance._therapy_tracker = TherapyTracker()
        instance._therapy_tracker.start_session(5300, 85, person_id="person.bob")
        session = instance._therapy_tracker._current_session
        session.start_time = datetime.now(UTC) - timedelta(minutes=2)

        instance._available = True
        instance._light_on = True
        instance._color_on = True

        off = bytearray(10)
        off[6] = 0x08  # status payload, not a heartbeat
        off[8] = 255  # version 255: device off
        await instance._handle_notification(MagicMock(), as_tl_frame(off))

        mock_hass.bus.async_fire.assert_called_once()
        event_name, payload = mock_hass.bus.async_fire.call_args[0]
        assert event_name == EVENT_THERAPY_SESSION
        assert payload["person_id"] == "person.bob"


class TestNoEventWhenNoActiveSession:
    """Ending with no active session does not fire an event."""

    def test_no_event_when_no_active_session(self) -> None:
        """Calling _end_therapy_and_emit with no active session fires no event."""
        mock_hass = _make_mock_hass()
        instance = _make_beurer_instance(hass=mock_hass)
        mock_entry = MagicMock()
        mock_entry.entry_id = "entry_empty"
        instance._entry = mock_entry
        instance._device_name = "Empty Lamp"

        # No session started — end_session returns None
        instance._end_therapy_and_emit()

        mock_hass.bus.async_fire.assert_not_called()

    def test_no_event_when_hass_is_none(self) -> None:
        """No event fired when hass is None (e.g. in offline tests)."""
        instance = _make_beurer_instance(hass=None)
        mock_entry = MagicMock()
        mock_entry.entry_id = "entry_no_hass"
        instance._entry = mock_entry
        instance._device_name = "No Hass Lamp"

        from custom_components.beurer_daylight_lamps.therapy import TherapyTracker

        instance._therapy_tracker = TherapyTracker()
        instance._therapy_tracker.start_session(5300, 100, person_id=None)
        session = instance._therapy_tracker._current_session
        session.start_time = datetime.now(UTC) - timedelta(minutes=5)

        # Should not raise; hass is None so no event emitted
        instance._end_therapy_and_emit()
        # No assertion needed — the test passes if no AttributeError is raised

    def test_no_event_for_handle_device_off_when_lamp_already_off(self) -> None:
        """_handle_device_off does not fire event if lamp was already off."""
        mock_hass = _make_mock_hass()
        instance = _make_beurer_instance(hass=mock_hass)
        mock_entry = MagicMock()
        mock_entry.entry_id = "entry_already_off"
        instance._entry = mock_entry
        instance._device_name = "Already Off"

        # Lamp is already marked off — no session to end
        instance._light_on = False
        instance._color_on = False

        instance._handle_device_off()

        mock_hass.bus.async_fire.assert_not_called()


# ---------------------------------------------------------------------------
# Aggregation helper tests
# ---------------------------------------------------------------------------


def _make_session(
    person_id: str | None,
    is_therapy: bool,
    start_offset_minutes: float,
    duration_minutes: float | None = 10.0,
) -> TherapySession:
    """Build a session that started start_offset_minutes ago.

    duration_minutes=None leaves it running (no end time).
    """
    start = datetime.now(UTC) - timedelta(minutes=start_offset_minutes)
    return TherapySession(
        start_time=start,
        end_time=None
        if duration_minutes is None
        else start + timedelta(minutes=duration_minutes),
        color_temp_kelvin=5300 if is_therapy else 3000,
        person_id=person_id,
    )


def _make_tracker(
    sessions: list[TherapySession],
    current_session: TherapySession | None = None,
) -> TherapyTracker:
    """Build a real TherapyTracker with the given history and running session."""
    tracker = TherapyTracker(sessions=sessions)
    tracker._current_session = current_session
    return tracker


def _make_entry_with_tracker(tracker: MagicMock) -> MagicMock:
    """Build a mock config entry whose runtime_data.instance.therapy_tracker is tracker."""
    entry = MagicMock()
    entry.runtime_data.instance.therapy_tracker = tracker
    return entry


def _make_hass_with_entries(entries: list) -> MagicMock:
    """Build a mock hass whose loaded config entries are entries."""
    hass = MagicMock()
    hass.data = {}
    hass.config_entries.async_loaded_entries.return_value = entries
    return hass


class TestAggregationHelpers:
    """Unit tests for therapy_hub aggregation pure functions."""

    @pytest.fixture(autouse=True)
    def _local_noon(self, freezer) -> None:
        """Pin the clock to local noon: sessions minutes ago must not cross midnight."""
        freezer.move_to(dt_util.start_of_local_day() + timedelta(hours=12))

    def test_today_minutes_for_aggregates_across_lamps(self) -> None:
        """today_minutes_for sums qualifying sessions for one person across all entries."""
        from custom_components.beurer_daylight_lamps.therapy_hub import (
            today_minutes_for,
        )

        # Two lamps, each with one session for person.alice today
        s1 = _make_session(
            "person.alice",
            is_therapy=True,
            start_offset_minutes=60,
            duration_minutes=15.0,
        )
        s2 = _make_session(
            "person.alice",
            is_therapy=True,
            start_offset_minutes=30,
            duration_minutes=20.0,
        )
        tracker1 = _make_tracker([s1])
        tracker2 = _make_tracker([s2])
        entry1 = _make_entry_with_tracker(tracker1)
        entry2 = _make_entry_with_tracker(tracker2)
        hass = _make_hass_with_entries([entry1, entry2])

        result = today_minutes_for(hass, "person.alice")

        assert result == 35.0

    def test_today_minutes_for_only_today(self) -> None:
        """Sessions from yesterday are excluded."""
        from custom_components.beurer_daylight_lamps.therapy_hub import (
            today_minutes_for,
        )

        # Session started 26 hours ago (yesterday)
        yesterday_session = _make_session(
            "person.alice",
            is_therapy=True,
            start_offset_minutes=26 * 60,
            duration_minutes=10.0,
        )
        tracker = _make_tracker([yesterday_session])
        entry = _make_entry_with_tracker(tracker)
        hass = _make_hass_with_entries([entry])

        result = today_minutes_for(hass, "person.alice")

        assert result == 0.0

    def test_today_minutes_for_only_qualifying(self) -> None:
        """Sessions that are not is_therapy_light are excluded."""
        from custom_components.beurer_daylight_lamps.therapy_hub import (
            today_minutes_for,
        )

        # Not therapy light (is_therapy_light=False)
        non_therapy = _make_session(
            "person.alice",
            is_therapy=False,
            start_offset_minutes=60,
            duration_minutes=15.0,
        )
        tracker = _make_tracker([non_therapy])
        entry = _make_entry_with_tracker(tracker)
        hass = _make_hass_with_entries([entry])

        result = today_minutes_for(hass, "person.alice")

        assert result == 0.0

    def test_today_minutes_for_only_matching_person(self) -> None:
        """Sessions for other persons are excluded."""
        from custom_components.beurer_daylight_lamps.therapy_hub import (
            today_minutes_for,
        )

        alice_session = _make_session(
            "person.alice",
            is_therapy=True,
            start_offset_minutes=60,
            duration_minutes=15.0,
        )
        bob_session = _make_session(
            "person.bob",
            is_therapy=True,
            start_offset_minutes=60,
            duration_minutes=20.0,
        )
        tracker = _make_tracker([alice_session, bob_session])
        entry = _make_entry_with_tracker(tracker)
        hass = _make_hass_with_entries([entry])

        result = today_minutes_for(hass, "person.alice")

        assert result == 15.0

    def test_today_minutes_for_includes_active_session(self) -> None:
        """The current (in-progress) session counts if it qualifies."""
        from custom_components.beurer_daylight_lamps.therapy_hub import (
            today_minutes_for,
        )

        active = _make_session(
            "person.alice",
            is_therapy=True,
            start_offset_minutes=5,
            duration_minutes=5.0,
        )
        tracker = _make_tracker([], current_session=active)
        entry = _make_entry_with_tracker(tracker)
        hass = _make_hass_with_entries([entry])

        result = today_minutes_for(hass, "person.alice")

        assert result == 5.0

    async def test_today_follows_local_midnight(self, hass, freezer) -> None:
        """A session after local midnight counts for the new day (Berlin, UTC+1).

        With UTC days, minutes from 00:00-01:00 local time were booked on the
        previous day, so today's per-person counter missed them.
        """
        from custom_components.beurer_daylight_lamps.therapy_hub import (
            today_minutes_for,
        )

        await hass.config.async_set_time_zone("Europe/Berlin")
        freezer.move_to("2026-11-25 11:00:00+00:00")  # 12:00 local
        early = _make_session(
            "person.alice",
            is_therapy=True,
            start_offset_minutes=690,  # 00:30 local = 23:30 UTC the day before
            duration_minutes=20.0,
        )
        entry = _make_entry_with_tracker(_make_tracker([early]))

        assert (
            today_minutes_for(_make_hass_with_entries([entry]), "person.alice") == 20.0
        )

    def test_week_minutes_for_includes_whole_week(self) -> None:
        """week_minutes_for sums sessions from the start of the current week."""
        from custom_components.beurer_daylight_lamps.therapy_hub import week_minutes_for

        # Offsets must straddle the current week boundary regardless of weekday,
        # otherwise "3 days ago" can fall into last week (e.g., when run Mon-Wed).
        now = datetime.now(UTC)
        week_start = start_of_local_week()
        in_week_offset = (
            now - (week_start + timedelta(minutes=1))
        ).total_seconds() / 60
        last_week_offset = (
            now - (week_start - timedelta(minutes=1))
        ).total_seconds() / 60

        this_week = _make_session(
            "person.alice",
            is_therapy=True,
            start_offset_minutes=in_week_offset,
            duration_minutes=30.0,
        )
        last_week = _make_session(
            "person.alice",
            is_therapy=True,
            start_offset_minutes=last_week_offset,
            duration_minutes=20.0,
        )
        tracker = _make_tracker([this_week, last_week])
        entry = _make_entry_with_tracker(tracker)
        hass = _make_hass_with_entries([entry])

        result = week_minutes_for(hass, "person.alice")

        # Only this_week should be counted (30 min); last_week is outside this week
        assert result == 30.0

    def test_goal_progress_for_caps_at_100(self) -> None:
        """goal_progress_for returns at most 100 even when minutes exceed goal."""
        from custom_components.beurer_daylight_lamps.therapy_hub import (
            goal_progress_for,
        )

        # 60 minutes done today, goal is only 30
        s = _make_session(
            "person.alice",
            is_therapy=True,
            start_offset_minutes=90,
            duration_minutes=60.0,
        )
        tracker = _make_tracker([s])
        entry = _make_entry_with_tracker(tracker)
        hass = _make_hass_with_entries([entry])

        result = goal_progress_for(hass, "person.alice", goal_minutes=30)

        assert result == 100

    def test_goal_progress_for_zero_goal(self) -> None:
        """goal_progress_for returns 0 when goal_minutes is 0 (avoid division by zero)."""
        from custom_components.beurer_daylight_lamps.therapy_hub import (
            goal_progress_for,
        )

        hass = _make_hass_with_entries([])

        result = goal_progress_for(hass, "person.alice", goal_minutes=0)

        assert result == 0


class TestImplicitSessionEnd:
    """Verify that start_session returns the displaced session and callers fire the event."""

    def test_start_session_returns_ended_session(self) -> None:
        """TherapyTracker.start_session returns the previously active session when one is displaced."""
        from custom_components.beurer_daylight_lamps.therapy import TherapyTracker

        tracker = TherapyTracker()
        # Start session for person A
        tracker.start_session(5300, 100, person_id="person.alice")
        # Backdate to ensure session qualifies (>= 1 min, therapy light)
        from datetime import UTC, datetime, timedelta

        tracker._current_session.start_time = datetime.now(UTC) - timedelta(minutes=5)

        # Starting session for person B should return A's ended session
        returned = tracker.start_session(5300, 100, person_id="person.bob")

        assert returned is not None
        assert returned.person_id == "person.alice"
        assert returned.end_time is not None  # was ended
        assert tracker._current_session.person_id == "person.bob"

    def test_start_session_returns_none_when_no_prior_session(self) -> None:
        """TherapyTracker.start_session returns None when no prior session was active."""
        from custom_components.beurer_daylight_lamps.therapy import TherapyTracker

        tracker = TherapyTracker()
        returned = tracker.start_session(5300, 100, person_id="person.alice")

        assert returned is None

    def test_implicit_end_fires_event_at_instance_level(self) -> None:
        """When start_session displaces an old session, an event is fired for the old session."""
        mock_hass = _make_mock_hass()
        instance = _make_beurer_instance(hass=mock_hass)
        mock_entry = MagicMock()
        mock_entry.entry_id = "entry_implicit"
        instance._entry = mock_entry
        instance._device_name = "Implicit Lamp"

        from datetime import UTC, datetime, timedelta

        from custom_components.beurer_daylight_lamps.therapy import TherapyTracker

        instance._therapy_tracker = TherapyTracker()

        # Directly start session for person A (bypassing _track_therapy_from_rgb)
        instance._therapy_tracker.start_session(5300, 100, person_id="person.alice")
        instance._therapy_tracker._current_session.start_time = datetime.now(
            UTC
        ) - timedelta(minutes=5)

        # Now simulate a second start_session (person B) via _emit_session_end path
        ended = instance._therapy_tracker.start_session(
            5300, 100, person_id="person.bob"
        )
        instance._emit_session_end(ended)

        # Event for person A should have fired once
        mock_hass.bus.async_fire.assert_called_once()
        event_name, payload = mock_hass.bus.async_fire.call_args[0]
        assert event_name == EVENT_THERAPY_SESSION
        assert payload["person_id"] == "person.alice"

    def test_implicit_end_no_event_when_no_prior_session(self) -> None:
        """_emit_session_end(None) does not fire any event."""
        mock_hass = _make_mock_hass()
        instance = _make_beurer_instance(hass=mock_hass)
        instance._entry = MagicMock()
        instance._device_name = "Empty"

        instance._emit_session_end(None)

        mock_hass.bus.async_fire.assert_not_called()


# ---------------------------------------------------------------------------
# I4: light_entity_id present in event payload
# ---------------------------------------------------------------------------


class TestLightEntityIdInPayload:
    """Verify that EVENT_THERAPY_SESSION payload includes light_entity_id."""

    def test_event_payload_includes_light_entity_id(self) -> None:
        """light_entity_id from the entity registry is included in the event payload."""
        mock_hass = _make_mock_hass()
        instance = _make_beurer_instance(hass=mock_hass)
        mock_entry = MagicMock()
        mock_entry.entry_id = "entry_light"
        instance._entry = mock_entry
        instance._device_name = "Light Lamp"

        from datetime import UTC, datetime, timedelta

        from custom_components.beurer_daylight_lamps.therapy import TherapyTracker

        instance._therapy_tracker = TherapyTracker()
        instance._therapy_tracker.start_session(5300, 100, person_id="person.alice")
        instance._therapy_tracker._current_session.start_time = datetime.now(
            UTC
        ) - timedelta(minutes=5)

        # Mock the entity registry to return a known entity_id
        mock_registry = MagicMock()
        mock_registry.async_get_entity_id.return_value = "light.beurer_tl100"

        with patch(
            "custom_components.beurer_daylight_lamps.beurer_daylight_lamps.er.async_get",
            return_value=mock_registry,
        ):
            instance._end_therapy_and_emit()

        mock_hass.bus.async_fire.assert_called_once()
        _, payload = mock_hass.bus.async_fire.call_args[0]
        assert "light_entity_id" in payload
        assert payload["light_entity_id"] == "light.beurer_tl100"

    def test_event_payload_light_entity_id_none_when_not_found(self) -> None:
        """light_entity_id is None when the entity registry lookup returns nothing."""
        mock_hass = _make_mock_hass()
        instance = _make_beurer_instance(hass=mock_hass)
        mock_entry = MagicMock()
        mock_entry.entry_id = "entry_no_light"
        instance._entry = mock_entry
        instance._device_name = "No Light"

        from datetime import UTC, datetime, timedelta

        from custom_components.beurer_daylight_lamps.therapy import TherapyTracker

        instance._therapy_tracker = TherapyTracker()
        instance._therapy_tracker.start_session(5300, 100, person_id=None)
        instance._therapy_tracker._current_session.start_time = datetime.now(
            UTC
        ) - timedelta(minutes=5)

        mock_registry = MagicMock()
        mock_registry.async_get_entity_id.return_value = None

        with patch(
            "custom_components.beurer_daylight_lamps.beurer_daylight_lamps.er.async_get",
            return_value=mock_registry,
        ):
            instance._end_therapy_and_emit()

        _, payload = mock_hass.bus.async_fire.call_args[0]
        assert payload["light_entity_id"] is None
