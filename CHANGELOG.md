# Changelog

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
