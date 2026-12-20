"""Read-only API detection against the configured charger."""
import asyncio
from .goe_v1 import GoeV1Client
from .goe_v2 import GoeV2Client

async def probe(config, session):
    clients = {"v1": GoeV1Client, "v2": GoeV2Client}
    versions = ("v2", "v1") if config.api_version == "auto" else (config.api_version,)
    for version in versions:
        client = clients[version](config, session)
        try:
            snapshot = await client.get_snapshot()
        except asyncio.CancelledError:
            raise
        except Exception:
            continue
        return version, client, snapshot
    raise ConnectionError("No compatible go-e HTTP API found")
