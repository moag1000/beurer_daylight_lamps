"""connect(), post-connect setup and repair issues of BeurerInstance."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bleak.exc import BleakError
from bleak_retry_connector import (
    BleakAbortedError,
    BleakConnectionError,
    BleakNotFoundError,
    BleakOutOfConnectionSlotsError,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from custom_components.beurer_daylight_lamps import beurer_daylight_lamps as mod
from custom_components.beurer_daylight_lamps.beurer_daylight_lamps import (
    BeurerInstance,
)
from custom_components.beurer_daylight_lamps.const import (
    CMD_DEVICE_PERMISSION,
    CMD_SETTINGS_READ,
    CMD_WL75_PERMISSION,
    DOMAIN,
    READ_CHARACTERISTIC_UUID,
    WRITE_CHARACTERISTIC_UUID,
)

M = "custom_components.beurer_daylight_lamps.beurer_daylight_lamps"


@pytest.fixture(autouse=True)
def no_sleep():
    with patch(f"{M}.asyncio.sleep", new=AsyncMock()):
        yield


def make_instance(name: str = "TL100", hass=None) -> BeurerInstance:
    device = MagicMock()
    device.address = "AA:BB:CC:DD:EE:FF"
    device.name = name
    return BeurerInstance(device, rssi=-60, hass=hass)


def gatt_client(uuids=(READ_CHARACTERISTIC_UUID, WRITE_CHARACTERISTIC_UUID)):
    client = MagicMock()
    client.is_connected = True
    service = MagicMock()
    service.characteristics = [MagicMock(uuid=u) for u in uuids]
    client.services = [service]
    client.start_notify = AsyncMock()
    client.stop_notify = AsyncMock()
    client.disconnect = AsyncMock()
    return client


class TestSetupAfterConnect:
    """Characteristic discovery and the initial command sequence."""

    async def test_no_client(self) -> None:
        assert not await make_instance()._setup_after_connect()

    async def test_missing_characteristics(self) -> None:
        inst = make_instance()
        inst._client = gatt_client(uuids=(READ_CHARACTERISTIC_UUID,))
        inst.disconnect = AsyncMock()
        assert not await inst._setup_after_connect()
        inst.disconnect.assert_awaited_once()

    async def _run(self, inst: BeurerInstance) -> list[list[int]]:
        inst._send_packet = AsyncMock(return_value=True)
        inst._request_status = AsyncMock()
        inst.sync_time = AsyncMock(return_value=True)
        inst.query_settings = AsyncMock(return_value=True)
        inst._trigger_update = AsyncMock()
        assert await inst._setup_after_connect()
        assert inst._available
        inst._trigger_update.assert_awaited_once()
        return [c.args[0] for c in inst._send_packet.await_args_list]

    async def test_tl_sequence(self) -> None:
        inst = make_instance()
        inst._client = gatt_client()
        packets = await self._run(inst)
        assert packets == [[CMD_DEVICE_PERMISSION], [CMD_SETTINGS_READ]]
        inst.sync_time.assert_awaited_once()

    async def test_tl_settings_known(self) -> None:
        inst = make_instance()
        inst._client = gatt_client()
        inst._feedback_enabled = True
        assert await self._run(inst) == [[CMD_DEVICE_PERMISSION]]

    async def test_wl90_queries_alarms_radio_music(self) -> None:
        inst = make_instance("WL90_1234")
        inst._client = gatt_client()
        packets = await self._run(inst)
        assert len(packets) == 2 + 3 + 2

    async def test_wl75_sequence(self) -> None:
        inst = make_instance("WL75_1234")
        inst._client = gatt_client()
        inst._wl90.query_radio_status = AsyncMock(return_value=True)
        packets = await self._run(inst)
        assert packets[0] == [CMD_WL75_PERMISSION, 0x75]
        assert len(packets) == 3  # permission + two alarm reads
        inst.query_settings.assert_awaited_once()
        inst._wl90.query_radio_status.assert_awaited_once()

    async def test_notify_retries_transient_abort(self) -> None:
        inst = make_instance()
        client = gatt_client()
        client.start_notify = AsyncMock(
            side_effect=[BleakError("BluetoothGATTNotifyResponse lost"), None]
        )
        inst._client = client
        await self._run(inst)
        assert client.start_notify.await_count == 2

    async def test_notify_other_error_raises(self) -> None:
        inst = make_instance()
        client = gatt_client()
        client.start_notify = AsyncMock(side_effect=BleakError("nope"))
        inst._client = client
        with pytest.raises(BleakError):
            await inst._setup_after_connect()


class TestConnect:
    """connect() outcomes."""

    @pytest.fixture(autouse=True)
    def no_bluetooth_stack(self):
        """No scanner has seen the lamp: connect() keeps its cached device."""
        with (
            patch(f"{M}.bluetooth.async_ble_device_from_address", return_value=None),
            patch(
                f"{M}.bluetooth.async_address_reachability_diagnostics",
                return_value="1 scanner, no free slots",
            ),
        ):
            yield

    async def test_already_connected(self) -> None:
        inst = make_instance()
        inst._client = gatt_client()
        with patch(f"{M}.establish_connection") as est:
            assert await inst.connect()
        est.assert_not_called()

    async def test_success_tracks_reconnects(self, hass: HomeAssistant) -> None:
        inst = make_instance(hass=hass)
        client = gatt_client()
        with (
            patch(f"{M}.establish_connection", new=AsyncMock(return_value=client)),
            patch.object(
                inst, "_setup_after_connect", new=AsyncMock(return_value=True)
            ),
            patch.object(inst, "_start_watchdog") as watchdog,
        ):
            assert await inst.connect()
            assert inst._client is client
            assert inst.reconnect_count == 0  # the first connection
            watchdog.assert_called_once()

            client.is_connected = False
            with patch.object(inst, "_auto_reconnect", new=AsyncMock()):
                inst._on_disconnect(client)
            assert await inst.connect()
        assert inst.reconnect_count == 1
        assert inst._signal_health.reconnects_in_window(time.time()) == 1

    async def test_connects_with_connectable_device(self, hass: HomeAssistant) -> None:
        """The connectable BLEDevice from HA is used, also on each retry."""
        inst = make_instance(hass=hass)
        cached = inst._ble_device
        fresh = MagicMock()
        captured = {}

        async def fake_establish(client_class, device, name, **kwargs):
            captured["device"] = device
            captured["cb"] = kwargs["ble_device_callback"]
            raise BleakNotFoundError("gone")

        with (
            patch(f"{M}.establish_connection", new=fake_establish),
            patch(
                f"{M}.bluetooth.async_ble_device_from_address", return_value=fresh
            ) as lookup,
        ):
            assert not await inst.connect()
            assert captured["device"] is fresh
            assert captured["cb"]() is fresh
        lookup.assert_called_with(hass, inst.mac, connectable=True)
        # Not seen by a connectable scanner: keep the last known device
        with patch(f"{M}.bluetooth.async_ble_device_from_address", return_value=None):
            assert captured["cb"]() is fresh
        assert cached is not fresh

    async def test_setup_failure(self) -> None:
        inst = make_instance()
        with (
            patch(
                f"{M}.establish_connection", new=AsyncMock(return_value=gatt_client())
            ),
            patch.object(
                inst, "_setup_after_connect", new=AsyncMock(return_value=False)
            ),
        ):
            assert not await inst.connect()

    @pytest.mark.parametrize(
        "error",
        [
            BleakNotFoundError("not found"),
            BleakAbortedError("aborted"),
            BleakConnectionError("failed"),
            BleakError("changed connection status while waiting"),
            TimeoutError("slow"),
        ],
    )
    async def test_errors_disconnect(
        self, hass: HomeAssistant, error: Exception
    ) -> None:
        inst = make_instance(hass=hass)
        inst.disconnect = AsyncMock()
        with patch(f"{M}.establish_connection", new=AsyncMock(side_effect=error)):
            assert not await inst.connect()
        inst.disconnect.assert_awaited_once()

    async def test_out_of_slots_raises_issue(self, hass: HomeAssistant) -> None:
        inst = make_instance(hass=hass)
        inst.disconnect = AsyncMock()
        issues = ir.async_get(hass)
        with (
            patch(
                f"{M}.establish_connection",
                new=AsyncMock(side_effect=BleakOutOfConnectionSlotsError("full")),
            ),
            patch(
                f"{M}.bluetooth.async_ble_device_from_address",
                return_value=inst._ble_device,
            ),
        ):
            assert not await inst.connect()
        issue = issues.async_get_issue(DOMAIN, "adapter_full_aabbccddeeff")
        assert issue.translation_placeholders["reachability"] == (
            "1 scanner, no free slots"
        )
        with (
            patch(
                f"{M}.establish_connection", new=AsyncMock(return_value=gatt_client())
            ),
            patch.object(
                inst, "_setup_after_connect", new=AsyncMock(return_value=True)
            ),
            patch.object(inst, "_start_watchdog"),
        ):
            inst._client = None
            assert await inst.connect()
        assert issues.async_get_issue(DOMAIN, "adapter_full_aabbccddeeff") is None

    async def test_lamp_out_of_range_is_not_a_full_adapter(
        self, hass: HomeAssistant, caplog: pytest.LogCaptureFixture
    ) -> None:
        """HA raises the out-of-slots error also when no scanner sees the lamp."""
        inst = make_instance(hass=hass)
        inst.disconnect = AsyncMock()
        inst._raise_adapter_full_issue()  # left over from an earlier attempt
        with (
            patch(
                f"{M}.establish_connection",
                new=AsyncMock(side_effect=BleakOutOfConnectionSlotsError("no backend")),
            ),
            patch(f"{M}.bluetooth.async_ble_device_from_address", return_value=None),
        ):
            assert not await inst.connect()
        issue_id = "adapter_full_aabbccddeeff"
        assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None
        assert "not in range or not advertising" in caplog.text
        assert "capacity" not in caplog.text

    def test_issue_helpers_without_hass(self) -> None:
        inst = make_instance()
        inst._raise_adapter_full_issue()
        inst._clear_adapter_full_issue()
        inst._update_signal_issue()
        assert inst._device_display_name() == "AA:BB:CC:DD:EE:FF"


class TestSignalIssue:
    """Weak-connection repair issue."""

    async def test_raise_and_clear(self, hass: HomeAssistant) -> None:
        inst = make_instance(hass=hass)
        issues = ir.async_get(hass)
        issue_id = inst._weak_connection_issue_id()
        with patch.object(
            inst._signal_health, "problem", return_value=mod.PROBLEM_WEAK_SIGNAL
        ):
            inst._update_signal_issue()
            inst._update_signal_issue()  # unchanged: no-op
        issue = issues.async_get_issue(DOMAIN, issue_id)
        assert issue.translation_key == "weak_signal"
        with patch.object(inst._signal_health, "problem", return_value="reconnects"):
            inst._update_signal_issue()
        assert issues.async_get_issue(DOMAIN, issue_id).translation_key == (
            "frequent_reconnects"
        )
        with patch.object(inst._signal_health, "problem", return_value=None):
            inst._update_signal_issue()
        assert issues.async_get_issue(DOMAIN, issue_id) is None

    async def test_shutdown_clears_issue(self, hass: HomeAssistant) -> None:
        inst = make_instance(hass=hass)
        with patch.object(
            inst._signal_health, "problem", return_value=mod.PROBLEM_WEAK_SIGNAL
        ):
            inst._update_signal_issue()
        await inst.shutdown()
        assert inst._closing
        assert (
            ir.async_get(hass).async_get_issue(DOMAIN, inst._weak_connection_issue_id())
            is None
        )


class TestUpdateAndDisconnect:
    """update() and disconnect() error handling."""

    async def test_update_cannot_connect(self) -> None:
        inst = make_instance()
        inst.connect = AsyncMock(return_value=False)
        inst._request_status = AsyncMock()
        await inst.update()
        inst._request_status.assert_not_awaited()

    @pytest.mark.parametrize("error", [BleakError("x"), TimeoutError(), OSError()])
    async def test_failed_poll_drops_dead_link(self, error: Exception) -> None:
        """A dead link found while polling is torn down, the poll does not fail."""
        inst = make_instance()
        inst._client = gatt_client()
        inst._client.write_gatt_char = AsyncMock(side_effect=error)
        inst._write_uuid = "w"

        async def drop_link() -> None:
            inst._client = None

        inst.disconnect = AsyncMock(side_effect=drop_link)
        inst.connect = AsyncMock(return_value=False)  # lamp stays out of reach
        await inst.update()
        inst.disconnect.assert_awaited_once()
        inst.connect.assert_awaited_once()  # one reconnect for the lost packet

    @pytest.mark.parametrize("error", [BleakError("x"), TimeoutError(), OSError()])
    async def test_disconnect_swallows_errors(self, error: Exception) -> None:
        inst = make_instance()
        client = gatt_client()
        client.stop_notify = AsyncMock(side_effect=error)
        client.disconnect = AsyncMock(side_effect=error)
        inst._client = client
        inst._read_uuid = READ_CHARACTERISTIC_UUID
        inst._available = True
        await inst.disconnect()
        assert not inst._available


@pytest.mark.usefixtures("bluetooth_ready")
async def test_adapter_full_fix_flow_shows_placeholders(hass: HomeAssistant) -> None:
    """The repair dialog of a full adapter names the lamp and the paths."""
    from homeassistant.components.repairs import repairs_flow_manager
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "repairs", {})
    assert await async_setup_component(hass, DOMAIN, {})
    inst = make_instance(hass=hass)
    with (
        patch(
            f"{M}.establish_connection",
            new=AsyncMock(side_effect=BleakOutOfConnectionSlotsError("full")),
        ),
        patch(
            f"{M}.bluetooth.async_ble_device_from_address",
            return_value=inst._ble_device,
        ),
        patch.object(inst, "reachability", return_value="1 scanner, no free slots"),
    ):
        assert not await inst.connect()
    await hass.async_block_till_done()

    flow = await repairs_flow_manager(hass).async_init(
        DOMAIN, data={"issue_id": "adapter_full_aabbccddeeff"}
    )

    assert flow["step_id"] == "confirm"
    assert flow["description_placeholders"] == {
        "mac": "AA:BB:CC:DD:EE:FF",
        "reachability": "1 scanner, no free slots",
    }
