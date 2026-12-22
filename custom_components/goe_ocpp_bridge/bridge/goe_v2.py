from __future__ import annotations

import aiohttp

from .config import GoeConfig
from .goe_client import GoeClient, normalize_host, number_or_none, request_goe
from .models import ChargerSnapshot, MeterReading, utc_now


class GoeV2Client(GoeClient):
    def __init__(self, config: GoeConfig, session: aiohttp.ClientSession):
        self.base_url = normalize_host(config.host)
        self.timeout = aiohttp.ClientTimeout(total=config.timeout_seconds)
        self.session = session

    async def close(self) -> None:
        return None  # The host owns the shared session

    async def get_snapshot(self) -> ChargerSnapshot:
        data = await request_goe(self.session, self.base_url, "/api/status", read_status=True, timeout=self.timeout)
        return parse_v2_status(data)

    async def start_charging(self) -> None:
        await request_goe(self.session, self.base_url, "/api/set", params={"frc": "2"}, timeout=self.timeout)

    async def stop_charging(self) -> None:
        await request_goe(self.session, self.base_url, "/api/set", params={"frc": "1"}, timeout=self.timeout)


def parse_v2_status(data: dict) -> ChargerSnapshot:
    from .goe_v1 import parse_v1_status
    mapped = parse_v1_status({"car": data.get("car"), "err": data.get("err", 0),
                              "alw": int(data.get("alw") in (True, 1, "1"))})
    status = mapped.status
    nrg = data.get("nrg") if isinstance(data.get("nrg"), list) else []
    voltage = number_or_none(nrg[0]) if len(nrg) > 0 else None
    raw_energy = number_or_none(data.get("eto"))
    raw_power = number_or_none(data.get("pwr"))
    phases = [number_or_none(v) for v in nrg[4:7]]
    current_a = max((v for v in phases if v is not None and v >= 0), default=None)
    power_w = raw_power if raw_power is not None else (number_or_none(nrg[11]) if len(nrg)>11 else None)
    energy_wh = raw_energy
    snapshot = ChargerSnapshot(
        status=status,
        meter=MeterReading(
            timestamp=utc_now(),
            energy_wh=energy_wh, session_energy_wh=number_or_none(data.get("wh")),
            power_w=power_w,
            current_a=current_a,
            voltage_v=voltage,
        ),
        raw=data, active_transaction_status=mapped.active_transaction_status,
    )

    return snapshot
