from __future__ import annotations

import asyncio
import base64
import logging
import time
from datetime import timezone
from typing import Any

from websockets.asyncio.client import connect
from ocpp.routing import on
from ocpp.v16 import ChargePoint as OcppChargePoint
from ocpp.v16 import call, call_result
from ocpp.v16.enums import RegistrationStatus

from .config import AppConfig
from .diagnostics import DiagnosticConnection, elapsed_ms, endpoint_summary, log_failure
from .goe_client import GoeClient
from .models import ChargerSnapshot
from .state import BridgeState, StateStore

LOGGER = logging.getLogger(__name__)
# Detached loggers suppress raw frames and Authorization headers for this bridge only.
WIRE_LOGGER = logging.Logger("goe_ocpp_private_wire", logging.CRITICAL + 1)
DIAG = logging.getLogger("custom_components.goe_ocpp_bridge.bridge.diagnostics")


class GoeOcppChargePoint(OcppChargePoint):
    def __init__(self, config: AppConfig, connection: Any, goe_client: GoeClient, state_store: StateStore, state: BridgeState):
        super().__init__(config.ocpp.charge_point_id, connection, logger=WIRE_LOGGER)
        self.registered = False
        self.commands = asyncio.Queue(maxsize=1)
        self.config = config
        self.goe_client = goe_client
        self.state_store = state_store
        self.state = state
        self.heartbeat_interval_seconds = config.bridge.heartbeat_interval_seconds

    async def call(self, payload, suppress=False, unique_id=None):
        """Report delivery and response-validation failures without changing OCPP semantics."""
        action = type(payload).__name__.removesuffix("Payload")
        started = time.monotonic()
        try:
            response = await super().call(payload, suppress=suppress, unique_id=unique_id)
        except Exception as exc:
            log_failure(LOGGER, f"OCPP {action} failed after {elapsed_ms(started):.1f}ms", exc)
            raise
        if response is None:
            LOGGER.warning("OCPP %s returned no successful response (CALLERROR suppressed by library)", action)
        else:
            DIAG.debug("OCPP %s response validated after %.1fms (including wait for call lock)", action, elapsed_ms(started))
        return response

    async def boot(self) -> None:
        while True:
            request = call.BootNotification(
                charge_point_model="go-eCharger",
                charge_point_vendor="go-e",
                firmware_version="unknown",
            )
            response = await self.call(request)
            if response is None:
                raise RuntimeError("Missing BootNotification response")
            LOGGER.info("BootNotification response: status=%s interval=%s", _enum_value(response.status), response.interval)

            if response.interval and response.interval > 0:
                self.heartbeat_interval_seconds = response.interval
                LOGGER.info("Using backend heartbeat interval: %s seconds", response.interval)

            status = _enum_value(response.status)
            if status == RegistrationStatus.accepted.value:
                return

            if status == RegistrationStatus.pending.value:
                retry_seconds = response.interval or self.config.bridge.reconnect_interval_seconds
                LOGGER.warning("BootNotification is pending. Retrying in %.1f seconds", retry_seconds)
                await asyncio.sleep(retry_seconds)
                continue

            raise RuntimeError(f"BootNotification was rejected by backend: {status}")

    async def send_heartbeat(self) -> None:
        response = await self.call(call.Heartbeat())
        DIAG.debug("Heartbeat completed; successful_response=%s", response is not None)

    async def send_status(self, snapshot: ChargerSnapshot) -> None:
        status = snapshot.status
        if self.state.active_transaction_id is not None and snapshot.active_transaction_status is not None:
            status = snapshot.active_transaction_status
        DIAG.debug(
            "Status mapping previous=%s current=%s connector=%s; connector 0=Available; errorCode=NoError",
            self.state.last_status, status.value, self.config.ocpp.connector_id,
        )
        if status.value == "Faulted":
            DIAG.debug("Faulted status uses generic OtherError mapping; raw go-e err is in HTTP diagnostics")
        await self.call(
            call.StatusNotification(
                connector_id=0,
                error_code="NoError",
                status="Available",
            )
        )
        await self.call(
            call.StatusNotification(
                connector_id=self.config.ocpp.connector_id,
                error_code="OtherError" if status.value == "Faulted" else "NoError",
                status=status.value,
            )
        )
        self.state.last_status = status.value
        await self.state_store.save(self.state)

    async def send_meter_values(self, snapshot: ChargerSnapshot) -> None:
        options = self.config.bridge
        mode = options.meter_values_mode
        if mode == "disabled" or (mode == "transaction_only" and self.state.active_transaction_id is None):
            DIAG.debug("Skipping MeterValues mode=%s transaction_active=%s",
                       mode, self.state.active_transaction_id is not None)
            return
        sampled_values = []
        meter = snapshot.meter
        effective_energy_wh = self._effective_meter_wh(snapshot)
        DIAG.debug(
            "MeterValues inputs: register_wh=%s session_wh=%s effective_register_wh=%s "
            "last_meter_wh=%s transaction_id=%s start_meter_wh=%s start_session_wh=%s",
            meter.energy_wh, meter.session_energy_wh, effective_energy_wh,
            self.state.last_meter_wh, self.state.active_transaction_id,
            self.state.transaction_start_meter_wh, self.state.transaction_start_session_wh,
        )
        if effective_energy_wh is not None:
            sampled_values.append(
                {
                    "value": (str(round(effective_energy_wh)) if options.meter_values_integer_wh
                              else str(round(effective_energy_wh, 3))),
                    "context": "Sample.Periodic",
                    "format": "Raw",
                    "measurand": "Energy.Active.Import.Register",
                    "unit": "Wh",
                }
            )
            self.state.last_meter_wh = effective_energy_wh
        if not options.meter_values_energy_only and meter.power_w is not None:
            sampled_values.append(
                {
                    "value": str(round(meter.power_w, 3)),
                    "context": "Sample.Periodic",
                    "format": "Raw",
                    "measurand": "Power.Active.Import",
                    "unit": "W",
                }
            )
        if not options.meter_values_energy_only and meter.current_a is not None:
            sampled_values.append(
                {
                    "value": str(round(meter.current_a, 3)),
                    "context": "Sample.Periodic",
                    "format": "Raw",
                    "measurand": "Current.Import",
                    "unit": "A",
                }
            )
        if not options.meter_values_energy_only and meter.voltage_v is not None:
            sampled_values.append(
                {
                    "value": str(round(meter.voltage_v, 3)),
                    "context": "Sample.Periodic",
                    "format": "Raw",
                    "measurand": "Voltage",
                    "unit": "V",
                }
            )
        if options.meter_values_energy_only and not sampled_values:
            DIAG.debug("Skipping MeterValues energy_only: no energy register")
            return
        missing = [name for name, value in (
            ("Energy.Active.Import.Register", effective_energy_wh),
            ("Power.Active.Import", meter.power_w),
            ("Current.Import", meter.current_a),
            ("Voltage", meter.voltage_v),
        ) if value is None and (not options.meter_values_energy_only or name == "Energy.Active.Import.Register")]
        DIAG.debug("MeterValues configured connector=%s samples=%s omitted_missing=%s",
                   self.config.ocpp.connector_id, len(sampled_values), missing)
        if not sampled_values:
            LOGGER.warning("No meter values available in go-e snapshot; skipping MeterValues")
            return

        timestamp = meter.timestamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        await self.call(
            call.MeterValues(
                connector_id=self.config.ocpp.connector_id,
                meter_value=[{"timestamp": timestamp, "sampledValue": sampled_values}],
                transaction_id=self.state.active_transaction_id,
            )
        )
        await self.state_store.save(self.state)

    def ready(self):
        return (self.registered and not self.config.bridge.read_only
                and not self.goe_client.blocked and not self.goe_client.busy
                and self.state.pending is None)

    @on("RemoteStartTransaction")
    async def on_remote_start_transaction(self, id_tag, connector_id=None, charging_profile=None, **kwargs):
        from .runtime import can_start
        allowed = (self.ready() and self.config.bridge.allow_remote_start
                   and self.state.active_transaction_id is None and id_tag.strip()
                   and connector_id in (None, self.config.ocpp.connector_id)
                   and charging_profile is None and self.goe_client.snapshot.charger
                   and can_start(self.goe_client.snapshot.charger))
        if allowed:
            self.goe_client.busy = True
            self.commands.put_nowait(id_tag)
        return call_result.RemoteStartTransaction(status="Accepted" if allowed else "Rejected")

    @on("RemoteStopTransaction")
    async def on_remote_stop_transaction(self, transaction_id, **kwargs):
        allowed = (self.ready() and self.config.bridge.allow_remote_stop
                   and self.state.active_transaction_id == transaction_id
                   and self.goe_client.snapshot.charger is not None)
        if allowed:
            self.goe_client.busy = True
            self.commands.put_nowait(None)
        return call_result.RemoteStopTransaction(status="Accepted" if allowed else "Rejected")

    async def worker(self):
        while True:
            tag = await self.commands.get()
            try:
                if tag is None:
                    self.state.pending = "stop_requested"
                    await self.state_store.save(self.state)
                    await self.remote_stop()
                else:
                    await self.remote_start(tag)
            finally:
                self.goe_client.busy = False

    async def remote_start(self, tag):
        # Obtain backend approval before enabling the charger. An unanswered
        # start must never be resubmitted as a new billing transaction.
        snap = await self.goe_client.get_snapshot()
        from .runtime import can_start
        if not can_start(snap):
            return
        s = self.state
        s.pending = "start_unconfirmed"
        await self.state_store.save(s)
        response = await self.call(call.StartTransaction(
            connector_id=self.config.ocpp.connector_id, id_tag=tag,
            meter_start=round(snap.meter.energy_wh), timestamp=_timestamp(snap)))
        s.active_transaction_id = response.transaction_id
        s.transaction_start_meter_wh = s.last_meter_wh = snap.meter.energy_wh
        s.transaction_start_session_wh = snap.meter.session_energy_wh
        s.pending = "enable_unconfirmed"
        await self.state_store.save(s)
        if response.id_tag_info.get("status") != "Accepted":
            await self.finish(snap, "DeAuthorized")
            return
        try:
            enabled = await self.goe_client.control(True)
            if (enabled.meter.session_energy_wh is not None
                    and s.transaction_start_session_wh is not None
                    and enabled.meter.session_energy_wh < s.transaction_start_session_wh):
                s.transaction_start_session_wh = 0
        except Exception as exc:
            log_failure(LOGGER, "Start failed, revoking enable", exc)
            s.pending = "stop_requested"
            await self.state_store.save(s)
            await self.remote_stop()
            return
        s.pending = None
        await self.state_store.save(s)

    async def remote_stop(self):
        snap = await self.goe_client.get_snapshot()
        if str(snap.raw.get("car")) != "1" and str(snap.raw.get("alw")).lower() not in ("0","false"):
            snap = await self.goe_client.control(False)
        await self.finish(snap, "Remote")

    async def finish(self, snap, reason):
        s = self.state
        if s.stop_time is None:
            s.stop_time = _timestamp(snap)
            s.stop_meter = _meter_wh_as_int(self._effective_meter_wh(snap), s.last_meter_wh)
            s.pending = reason
            await self.state_store.save(s)
        await self.call(call.StopTransaction(transaction_id=s.active_transaction_id,
                        meter_stop=s.stop_meter, timestamp=s.stop_time, reason=s.pending))
        s.active_transaction_id = s.pending = s.stop_time = s.stop_meter = None
        s.transaction_start_meter_wh = s.transaction_start_session_wh = None
        await self.state_store.save(s)

    async def reconcile(self, snap):
        s = self.state
        if (self.config.bridge.read_only or self.goe_client.busy or self.goe_client.blocked
                or s.active_transaction_id is None):
            return
        self.goe_client.busy = True
        try:
            if s.stop_time is not None:
                await self.finish(snap, s.pending)
            elif s.pending in ("stop_requested", "enable_unconfirmed"):
                await self.remote_stop()
            elif str(snap.raw.get("car")) == "1":
                await self.finish(snap, "EVDisconnected")
            elif str(snap.raw.get("alw")).lower() in ("false","0"):
                await self.finish(snap, "Local")
        finally:
            self.goe_client.busy = False

    def _effective_meter_wh(self, snapshot: ChargerSnapshot) -> float | None:
        meter = snapshot.meter
        if (
            self.state.active_transaction_id is not None
            and self.state.transaction_start_meter_wh is not None
            and self.state.transaction_start_session_wh is not None
            and meter.session_energy_wh is not None
        ):
            session_delta = max(0.0, meter.session_energy_wh - self.state.transaction_start_session_wh)
            DIAG.debug("Register source: transaction start + session delta (%s Wh)", session_delta)
            if meter.session_energy_wh < self.state.transaction_start_session_wh:
                DIAG.debug("Session counter fell below start counter; existing calculation clamps delta to zero")
            return max(self.state.transaction_start_meter_wh + session_delta,
                       self.state.last_meter_wh or 0, meter.energy_wh or 0)
        DIAG.debug("Register source: go-e total energy register")
        return meter.energy_wh


async def run_bridge(config: AppConfig, goe_client: GoeClient, state_store: StateStore, on_connected=lambda value: None) -> None:
    started = time.monotonic()
    try:
        LOGGER.info("Connecting to OCPP backend: %s", endpoint_summary(config.ocpp.backend_url, config.ocpp.charge_point_id))
        DIAG.debug("WebSocket handshake requested subprotocol=ocpp1.6 basic_auth=%s", bool(config.ocpp.basic_auth_user))
        async with _connect_websocket(config) as websocket:
            LOGGER.info("WebSocket connected; negotiated OCPP subprotocol=%s elapsed=%.1fms",
                        "ocpp1.6" if websocket.subprotocol == "ocpp1.6" else "<none/unexpected>",
                        elapsed_ms(started))
            if websocket.subprotocol != "ocpp1.6":
                raise RuntimeError("Backend did not negotiate ocpp1.6")
            state = await state_store.load()
            charge_point = GoeOcppChargePoint(config, DiagnosticConnection(websocket, getattr(type(state_store), "record", None) and state_store.record), goe_client, state_store, state)
            try:
                await _wait_session_tasks(
                    asyncio.create_task(charge_point.start(), name="ocpp-receive"),
                    asyncio.create_task(_run_session(charge_point, on_connected), name="ocpp-session"),
                )
            finally:
                if config.bridge.debug_mode and config.bridge.debug_close_reason:
                    DIAG.debug("WebSocket close reason=%s", safe_close_reason(websocket.close_reason))
                DIAG.debug("WebSocket session ending; close_code=%s latency_seconds=%s",
                           websocket.close_code, websocket.latency)
    finally:
        if not config.bridge.read_only:
            goe_client.busy = False
        on_connected(False)


async def _run_session(charge_point: GoeOcppChargePoint, on_connected) -> None:
    await charge_point.boot()
    charge_point.registered = True
    on_connected(True)
    LOGGER.info("OCPP boot completed; starting heartbeat and telemetry")
    await charge_point.send_heartbeat()
    await _run_periodic_tasks(charge_point)


async def _wait_session_tasks(*tasks: asyncio.Task) -> None:
    # Observe receive-loop failures even during boot, and do not leave old
    # periodic tasks running when a session fails or is cancelled.
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def safe_close_reason(reason: str | None) -> str:
    # Peer-supplied strings may contain credentials. Only emit known literals.
    if not reason:
        return "<none>"
    if reason in ("Setup connection closed", "Policy Violation", "Unauthorized",
                  "Forbidden", "Invalid credentials", "Normal closure"):
        return reason
    return "<redacted>"


def _connect_websocket(config: AppConfig):
    return connect(
        config.ocpp.backend_url,
        subprotocols=["ocpp1.6"],
        additional_headers=_auth_headers(config) or None,
        ping_interval=config.bridge.websocket_ping_interval_seconds,
        ping_timeout=config.bridge.websocket_ping_timeout_seconds,
        open_timeout=10,
        close_timeout=5,
        logger=WIRE_LOGGER,
        proxy=None,
    )


async def _run_periodic_tasks(charge_point: GoeOcppChargePoint) -> None:
    heartbeat_task = asyncio.create_task(_heartbeat_loop(charge_point), name="heartbeat-loop")
    meter_task = asyncio.create_task(_meter_loop(charge_point), name="meter-loop")
    await _wait_session_tasks(heartbeat_task, meter_task, asyncio.create_task(charge_point.worker()))


async def _heartbeat_loop(charge_point: GoeOcppChargePoint) -> None:
    while True:
        await asyncio.sleep(charge_point.heartbeat_interval_seconds)
        await charge_point.send_heartbeat()


async def _meter_loop(charge_point: GoeOcppChargePoint) -> None:
    cycle = 0
    while True:
        cycle += 1
        started = time.monotonic()
        stage = "go-e status HTTP / parsing"
        DIAG.debug("Telemetry cycle %s begin", cycle)
        try:
            snapshot = await charge_point.goe_client.get_snapshot()
            stage = "OCPP transaction reconciliation"
            await charge_point.reconcile(snapshot)
            snapshot = await charge_point.goe_client.get_snapshot()
            stage = "OCPP StatusNotification"
            await charge_point.send_status(snapshot)
            stage = "OCPP MeterValues"
            if charge_point.config.bridge.read_only or not charge_point.goe_client.busy:
                await charge_point.send_meter_values(snapshot)
            DIAG.debug("Telemetry cycle %s finished elapsed=%.1fms", cycle, elapsed_ms(started))
        except Exception as exc:
            log_failure(LOGGER, f"Telemetry cycle {cycle} failed at {stage} after {elapsed_ms(started):.1f}ms", exc)
            if stage != "go-e status HTTP / parsing":
                raise
        await asyncio.sleep(charge_point.config.bridge.meter_interval_seconds)


def _auth_headers(config: AppConfig) -> dict[str, str]:
    user = config.ocpp.basic_auth_user
    password = config.ocpp.basic_auth_password
    if not user:
        return {}
    token = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {token}"}


def _timestamp(snapshot: ChargerSnapshot) -> str:
    return snapshot.meter.timestamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _meter_wh_as_int(*values: float | None) -> int:
    for value in values:
        if value is not None:
            return int(round(value))
    return 0


def _enum_value(value: Any) -> Any:
    return getattr(value, "value", value)

