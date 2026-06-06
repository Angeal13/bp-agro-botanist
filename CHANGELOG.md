# Changelog

All notable changes to this project are documented here.
Format: [Semantic Versioning](https://semver.org/)

---

## [Unreleased]
- Cybersecurity hardening (HMAC enforcement, SSL/TLS, per-node auth)

## [5.1.0] — 2025-06
### Fixed
- Frontend now loads farms and zones from API via `fetch()` — no hardcoded data
- `initHome()` async, shows loading state while API responds
- `ensureZones()` / `goFarm()` / `goZone()` await real zone data before render
- `fetchWx()` works with any number of API-loaded farms (no hardcoded indices)
- `updateKPIs()` uses `zone_count` from API as node proxy

## [5.0.0] — 2025-03
### Added
- Zone heatmap with 7-parameter overlay
- 30-day sparklines
- Alert summary panel
- Client filter

## [1.0.0] — 2025-01
### Added
- Initial release
