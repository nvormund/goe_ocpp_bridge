from __future__ import annotations

import aiohttp

from .config import GoeConfig
from .goe_client import GoeClient, log_snapshot, normalize_host, nrg_current_a, nrg_power_w, number_or_none, request_goe
from .models import ChargerSnapshot, ChargerStatus, MeterReading, utc_now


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
        raise RuntimeError("Read-only preview")

    async def stop_charging(self) -> None:
        raise RuntimeError("Read-only preview")


def parse_v2_status(data: dict) -> ChargerSnapshot:
    car_state = str(data.get("car", "0"))
    allow = str(data.get("alw", "0"))
    error = str(data.get("err", "0"))
    if error not in {"0", "None", "none", ""}:
        status = ChargerStatus.FAULTED
    elif car_state == "2" and allow == "1":
        status = ChargerStatus.CHARGING
    elif car_state in {"1", "2"}:
        status = ChargerStatus.PREPARING
    else:
        status = ChargerStatus.AVAILABLE

    nrg = data.get("nrg") if isinstance(data.get("nrg"), list) else []
    voltage = number_or_none(nrg[0]) if len(nrg) > 0 else None
    raw_energy = number_or_none(data.get("eto"))
    raw_power = number_or_none(data.get("pwr"))
    measured_current = nrg_current_a(nrg)
    raw_acu = number_or_none(data.get("acu"))
    energy_wh = raw_energy if raw_energy is not None else number_or_none(data.get("wh"))
    power_w = raw_power if raw_power is not None else nrg_power_w(nrg)
    current_a = measured_current if measured_current is not None else raw_acu

    snapshot = ChargerSnapshot(
        status=status,
        meter=MeterReading(
            timestamp=utc_now(),
            energy_wh=energy_wh,
            power_w=power_w,
            current_a=current_a,
            voltage_v=voltage,
        ),
        raw=data,
    )

    log_snapshot("v2", snapshot, {
        "status": "car/alw/err",
        "energy_wh": "eto" if raw_energy is not None else "wh (fallback)",
        "power_w": "pwr" if raw_power is not None else ("nrg[11] * 10" if number_or_none(nrg[11] if len(nrg) > 11 else None) is not None else "nrg[7..9] phase powers"),
        "current_a": "nrg[4..6] / 10 (max)" if measured_current is not None else ("acu" if raw_acu is not None else "missing"),
        "voltage_v": "nrg[0]",
    }, [key for key, value in (("eto", raw_energy), ("pwr", raw_power)) if value == 0] +
        (["acu"] if measured_current is None and raw_acu == 0 else []) +
        (["nrg[4..6] (zero currents ignored by existing parser)"]
         if measured_current is None and any(number_or_none(nrg[i]) == 0 for i in (4, 5, 6) if len(nrg) > i) else []))
    return snapshot

