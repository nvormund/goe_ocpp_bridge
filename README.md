# go-e OCPP Bridge

Connect your go-eCharger to an OCPP 1.6 JSON backend directly from Home Assistant using the charger's HTTP API v1 or v2. Manage charging sessions, track energy use and explore seven days of OCPP messages in the interactive **OCPP-Archiv** sidebar panel. No separate add-on is required.

## Installation and upgrade

Create one integration entry per charger. For updates, choose the [latest stable release](https://github.com/nvormund/goe_ocpp_bridge/releases/latest) after charging has finished. Use a controlled test session to verify your firmware, meter readings and backend before going live. The integration is not certified for billing.

1. Stop the old bridge and turn off its automatic startup. Close any outstanding transaction first. Never run two bridges with the same charger or OCPP identity. Back up HA and keep any old archives you need.
2. Install or update this custom repository as an integration through Marketplace, or copy custom_components/goe_ocpp_bridge to the HA custom_components directory. Restart HA. Existing entries keep their entities, settings and test mode. No app state or archive is imported.
3. For a new entry open Settings → Devices & services → Add integration → go-e OCPP Bridge. Enter the charger HTTP address, API version, full backend WebSocket URL (including the backend's required path and ID), charge point ID and connector number. The ID field does not append to the URL. Use a test endpoint for commissioning.
4. Check both connection sensors. Test mode sends BootNotification, Heartbeat, StatusNotification and any configured periodic MeterValues to the actual endpoint. It rejects remote commands and never writes to the charger. Polling continues when the backend disconnects. Reconnect attempts start after 10 seconds and slow down to every 5 minutes. If the backend rejects the credentials (HTTP 401 or 403), the bridge stops reconnecting and Home Assistant asks for new ones.
5. Under Devices & services → go-e OCPP Bridge → entry menu → Reconfigure, check the production URL, ID and credentials. Use verified wss:// for live operation. Basic auth requires WSS. Leave the password blank only to reuse it for the same endpoint and username. Protect HA backups and network access to the charger.
6. Enable remote start and/or stop as required. Both default to off. Choose transaction_only for periodic readings during an OCPP session, always for periodic telemetry even outside transactions, or disabled for no periodic readings. Saving returns to test mode. Open the device and turn off **Test mode** under Configuration to go live. Only administrators can operate the switch. Automations can still do so. The switch persists across restart and reloads only this entry. Finish outstanding transactions before switching or reconfiguring.

## Session behavior

- Remote starts require a connected vehicle, disabled charging permission, a usable meter, no fault, matching connector and no other transaction. Charging profiles are rejected. The backend must approve StartTransaction before the bridge enables charging. An accepted remote command acknowledges the request, not energy flow. Vehicle schedules can still delay charging.
- API v1 uses alw=1/0. API v2 uses frc=2/1 (forced on/off, not neutral). Check how this interacts with local schedules and existing automations. The bridge checks alw after commands. A failed enable triggers a compensating stop. Only the active transaction ID can be stopped remotely.
- The journal persists the transaction ID, baseline and pending stop. Reconnection does not automatically re-enable charging. Disconnection of the vehicle or local withdrawal of charging permission closes a tracked transaction. The bridge first withdraws charging permission and keeps the transaction open until the charger confirms. Failed stops are retried on every poll, even while the backend is offline. A lost stop reply retries the same stop data. Local charging without a remote start does not create an OCPP transaction.
- If a start reply is lost, check the backend for an open transaction and close it there if necessary. Only then acknowledge the lock in Reconfigure. Never clear a lock by deleting the entry. If HA was offline, independently check the meter and vehicle identity before relying on the session record.

## Sidebar panel

Open **OCPP-Archiv** in Home Assistant as an administrator. The German-language panel is installed with the integration. No separate dashboard resources are required. Reload the browser after the upgrade. The sidebar panel requires the Home Assistant frontend.

- Choose a bridge, local date/time range (browser time zone, end exclusive), transaction and message type. Clear all filters to return to the rolling week.
- Open a row to inspect the redacted JSON. Outbound frames are green, incoming frames blue. The first page refreshes every 15 seconds while visible unless Live is disabled. Browsing older pages pauses automatic updates.
- The power and energy curves use the transmitted MeterValues timestamps for the selected time and transaction. The message type filters only the log and exports. Up to 1,200 samples per curve are displayed. Energy-only mode has no power curve. Hover or touch to inspect a point.
- CSV and JSON download all pages of matching messages, newest first. Large exports use browser memory. The panel uses only local resources and has no charging controls.

## Seven-day archive

Each entry stores redacted OCPP frames in a SQLite file in the HA configuration directory. The latest 168 hours are searchable. The archive is limited to 512 MB. Beyond that the oldest records are dropped early. Older records expire from queries immediately and are purged during normal operation (roughly once per minute or sooner) and at startup. Writes are batched every ten seconds and flushed on normal shutdown, unload or read. Sudden power loss can lose buffered frames. The first upgrade imports the remaining 0.2.0 records once. Removing the integration entry deletes the archive. Protect the file and backups as they contain meter readings and transaction numbers.

Download diagnostics for a chronological preview of the latest 300 frames and archive_info. To read older records as an administrator, use Home Assistant's Actions tool. All fields are optional. Specify entry_id if several bridges are loaded.

```yaml
action: goe_ocpp_bridge.get_archive
data:
  start: "2026-12-22T18:00:00+01:00"
  end: "2026-12-22T19:00:00+01:00"
  action: MeterValues
  transaction_id: 42
  limit: 100
```

Times require Z or a UTC offset. Start is inclusive, end exclusive. Action names are case-sensitive and include results and errors. Transaction filtering covers messages carrying the ID and their correlated counterparts in new recordings. Unnumbered remote starts and legacy frames without IDs can be found by time or action. Results are newest first, 1–500 per page. Pass next_before_id as before_id with the same filters for older pages until null. Only sanitized summaries are stored, never credentials, idTags or raw frames.

## Development

Run python -m pip install -r requirements-test.txt and python -m pytest -q. For the HA lifecycle test use Python 3.14 with homeassistant==2026.12.0, ocpp==2.1.0 and websockets==16.0 and run python tools/ha_smoke.py. The test substitutes network discovery, a test HTTP session and a loopback socket for the WSS switch check. It does not validate production TLS or physical charging.

### Versioning

For each stable release, set the integration version in `manifest.json` to `X.Y.Z` and publish the tested commit on GitHub with the matching tag `vX.Y.Z`.

## Project history

This integration is based on [version 0.1.6 of the original standalone bridge](https://github.com/nvormund/go-e_v1_v2_OCPP_bridge_ha_addon/commit/4096ef361bbbbdba6b3258dfa973bd9e4f8795bd). The two projects are maintained separately.
