"""Configuration for the experimental read-only bridge."""
from dataclasses import dataclass

@dataclass(frozen=True)
class GoeConfig:
    host: str
    api_version: str = "auto"
    timeout_seconds: float = 5

@dataclass(frozen=True)
class OcppConfig:
    backend_url: str
    charge_point_id: str
    connector_id: int = 1
    basic_auth_user: str = ""
    basic_auth_password: str = ""

@dataclass(frozen=True)
class BridgeConfig:
    meter_interval_seconds: float = 30
    heartbeat_interval_seconds: float = 30
    reconnect_interval_seconds: float = 10
    websocket_ping_interval_seconds: float = 15
    websocket_ping_timeout_seconds: float = 20
    meter_values_mode: str = "disabled"
    meter_values_energy_only: bool = False
    meter_values_integer_wh: bool = False
    debug_mode: bool = False
    debug_close_reason: bool = True
    # Deliberately immutable safety gates for the first preview.
    dry_run: bool = True
    read_only: bool = True
    allow_remote_start: bool = False
    allow_remote_stop: bool = False

    def __post_init__(self):
        if not self.dry_run or not self.read_only or self.allow_remote_start or self.allow_remote_stop:
            raise ValueError("This preview supports read-only operation only")
        if self.meter_values_mode not in ("disabled", "always"):
            raise ValueError("Only disabled and always are supported in the read-only preview")
        for value in (self.meter_interval_seconds, self.heartbeat_interval_seconds,
                      self.reconnect_interval_seconds, self.websocket_ping_interval_seconds,
                      self.websocket_ping_timeout_seconds):
            if not 0 < value <= 86400:
                raise ValueError("Invalid interval")

@dataclass(frozen=True)
class AppConfig:
    goe: GoeConfig
    ocpp: OcppConfig
    bridge: BridgeConfig
