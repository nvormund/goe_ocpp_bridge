"""Transaction rules shared by charger polling and the OCPP session."""
from __future__ import annotations

from datetime import timezone

from .models import ChargerSnapshot
from .state import BridgeState


def timestamp(snapshot: ChargerSnapshot) -> str:
    return snapshot.meter.timestamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def charging_enabled(snapshot: ChargerSnapshot) -> bool:
    """True while the charger may deliver energy, now or (API v2 frc=2) later."""
    raw = snapshot.raw
    return str(raw.get("alw")).lower() not in ("0", "false") or str(raw.get("frc")) == "2"


def disconnected(snapshot: ChargerSnapshot) -> bool:
    return str(snapshot.raw.get("car")) == "1"


def effective_meter_wh(state: BridgeState, snapshot: ChargerSnapshot) -> float | None:
    meter = snapshot.meter
    if (state.active_transaction_id is not None
            and state.transaction_start_meter_wh is not None
            and state.transaction_start_session_wh is not None
            and meter.session_energy_wh is not None):
        delta = max(0.0, meter.session_energy_wh - state.transaction_start_session_wh)
        return max(state.transaction_start_meter_wh + delta, state.last_meter_wh or 0)
    return meter.energy_wh


def freeze_stop(state: BridgeState, snapshot: ChargerSnapshot, reason: str) -> bool:
    """Fix the stop record once, so later energy is never billed to this transaction."""
    if state.stop_time is not None:
        return False
    meter = effective_meter_wh(state, snapshot)
    state.stop_meter = round(next((v for v in (meter, state.last_meter_wh) if v is not None), 0))
    state.stop_time = timestamp(snapshot)
    state.pending = reason
    return True


def must_disable(state: BridgeState, snapshot: ChargerSnapshot) -> bool:
    """A tracked transaction is ending, but the charger is still enabled."""
    return (state.active_transaction_id is not None and charging_enabled(snapshot)
            and (state.stop_time is not None or disconnected(snapshot)
                 or state.pending in ("stop_requested", "enable_unconfirmed")))
