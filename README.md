# go-e OCPP Bridge — native Home Assistant preview

**Experimental read-only developer preview (0.1.0). Not a production or billing-ready release.** This is a separate port of the [existing Home Assistant add-on](https://github.com/nvormund/go-e_v1_v2_OCPP_bridge_ha_addon) at commit `4096ef361bbbbdba6b3258dfa973bd9e4f8795bd`. The add-on remains independent and unchanged.

This integration reads go-eCharger HTTP API v1/v2 and connects outward to an OCPP 1.6 JSON backend as a virtual charge point. It reports BootNotification, Heartbeat, StatusNotification and optionally MeterValues. Wallbox polling continues independently of backend availability.

**Safety constraints**
- Only use a test charger/backend and never run the original add-on and this integration against the same physical charger or OCPP identity simultaneously.
- Read-only is enforced in code: RemoteStartTransaction and RemoteStopTransaction are always rejected. No HTTP control requests are implemented in this preview. It does not start, settle or restore OCPP transactions, or generate MeterValues for transactions; periodic MeterValues are disabled by default.
- Connecting to an OCPP backend still sends operational information and registers the charge point; use a test identity, not a live/production identity.
- Use `wss://` for remote backends. Basic auth requires WSS and certificate verification. Local unencrypted `ws://` is supported for test servers without credentials.
- No archive, Ingress, or Supervisor stdin export yet; existing add-on data is not migrated.
- No HA control switch. Diagnostics deliberately exclude addresses, credentials and raw payloads.

## Manual test installation

1. Back up your HA configuration. Stop the original bridge for the test charger.
2. Copy the complete `custom_components/goe_ocpp_bridge` folder into your Home Assistant configuration directory (i.e. `config/custom_components/goe_ocpp_bridge`).
3. Restart Home Assistant. Look for **go-e OCPP Bridge (Preview)** under Settings → Devices & services → Add integration.
4. Enter your charger address, API version (auto/v1/v2), and **test** backend OCPP URL and ID. The setup checks only HTTP telemetry. The background task then connects to OCPP.
5. Keep periodic MeterValues set to disabled for the first check. Verify charger reachability and OCPP connection separately. The backend must negotiate `ocpp1.6`.
6. To stop the bridge, disable/remove the integration entry. It will close its WebSocket and polling tasks; it will not issue any charging commands.

The preview declares HA 2026.12.0 as its minimum Marketplace version; older versions have not been tested. No Marketplace catalog submission or release has been made. The configuration entry's basic auth password is stored by HA in its normal config entry storage, not encrypted by this integration; protect HA backups and filesystem. To change setup parameters in this first preview, remove and re-add the entry. This clears the preview's local cached state.

## Development

Core tests do not require HA or physical hardware:

```sh
python -m pip install -r requirements-test.txt
python -m pytest -q
```

Tests exercise v1 conversion and v2 zero values, read-only safety, actual localhost OCPP messages using the modern ocpp/websockets libraries, and cancellation. The port contains the MIT-licensed source derived from the upstream add-on; see LICENSE. The 15 core tests passed under Python 3.12.16 and 3.14.2. A local smoke test using Home Assistant 2026.12.0 passed actual config flow, setup, HTTP/OCPP traffic, entities, unload and reload with loopback servers. The sandbox test substitutes a test-owned aiohttp session for HA's network-discovery resolver and mocks interface enumeration. Physical wallbox and production backend tests, normal HA OS/container networking, and Marketplace validation remain pending.

To repeat the HA smoke test in a disposable Python 3.14 environment:

```sh
python -m pip install homeassistant==2026.12.0 ocpp==2.1.0 websockets==16.0
python tools/ha_smoke.py
```

## Roadmap

- Full HA setup/reload/disable tests, device and backend compatibility.
- Options/reconfigure flow, stable device identity, stricter API parsing.
- Fully safe transaction reconciliation and explicitly authorized remote controls.
- Restore bounded OCPP archive with authenticated HA access.
- Brand assets, release, Hassfest and HACS checks and Marketplace submission.
