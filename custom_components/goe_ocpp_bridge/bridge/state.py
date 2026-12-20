"""State model; persistence is injected by the host."""
from dataclasses import dataclass
from typing import Protocol

@dataclass
class BridgeState:
    last_status: str | None = None
    active_transaction_id: int | None = None
    active_id_tag: str | None = None
    transaction_start_meter_wh: float | None = None
    transaction_start_session_wh: float | None = None
    last_meter_wh: float | None = None

class StateStore(Protocol):
    async def load(self) -> BridgeState: ...
    async def save(self, state: BridgeState) -> None: ...
