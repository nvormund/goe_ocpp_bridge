# Changelog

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
