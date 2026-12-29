# Changelog

## 0.4.3
- Stop reconnecting when the OCPP backend rejects the credentials (HTTP 401 or 403) and ask for new ones in Home Assistant. Charger polling and local stops keep running. Test mode and open transactions are kept.
- Increase the delay between other reconnect attempts from 10 seconds up to 5 minutes. It starts over once a session has been stable for a minute.
- Declare the jsonschema requirement.

## 0.4.2
- Load TLS certificates in a separate thread so connecting to the backend no longer blocks the Home Assistant event loop. Certificate and host name checks are unchanged.

## 0.4.1
Security and robustness fixes.
- Withdraw charging permission before closing a transaction, including after the vehicle is unplugged. The next vehicle can no longer charge on a leftover release.
- Retry a failed stop from the charger polling loop, even while the OCPP backend is offline.
- Refuse WebSocket redirects so Basic auth credentials are never sent to another host.
- Only administrators can switch test mode. Automations are unaffected.
- Malformed OCPP frames and oversized numbers no longer block the archive, reload or test mode switch.
- Limit archive size, record size, write buffer and frame warnings.
- Pin GitHub Actions to commit SHAs and restrict the test workflow token.

## 0.4.0
- Admin-only OCPP-Archiv panel with live message log, JSON details, transaction and time filters, charts and complete filtered CSV/JSON downloads.
- Add read-only overview and entry selection to get_archive. No database or charging changes.

## 0.3.1
- Prevent a coarse total register from overriding a valid session delta during a transaction.
- Add Marketplace brand icon and validation workflows.

## 0.3.0
- Rolling 168-hour SQLite archive and one-time migration of retained 0.2.0 frames.
- Admin get_archive action with time, type, transaction and pagination filters.
- Latest 300 records remain available in diagnostics.

## 0.2.0
- Persistent test switch and reconfiguration with separate remote permissions.
- OCPP start/stop, transaction journal, retry, transaction-only meter values.
- Redacted diagnostics archive with 300 frames, API v2 control and metering changes.
- Loopback tests for both APIs and Home Assistant mode changes.

## 0.1.0 (developer preview, not released)
- Ported read-only HTTP/OCPP bridge into native Home Assistant config entry.
- Modern websockets asyncio transport and ocpp 2.1 classes.
- Independent charger polling and managed connection lifecycle.
- Sensor and connection entities, per-entry state storage, redacted diagnostics.
- Remote control, transaction migration, and archive deliberately deferred.
