# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.1] - 2026-12-19

### Fixed
- Explicitly set `_attr_entity_registry_enabled_default = True` on `LanDevicePresenceTracker` so newly configured `device_tracker.*` entities are enabled immediately (instead of defaulting to `disabled_by: integration`, which is Home Assistant's default for router `ScannerEntity` trackers).

## [1.0.0] - 2026-12-19

### Added
- Initial public release of **LAN Device Presence** (`lan_device_presence`) for Home Assistant `2026.x`.
- Multi-profile local LAN probing:
  - **`ios`**: UDP mDNS wake-up (`5353`) + TCP `lockdownd` (`62078`) + ICMP ping fallback + OS neighbor table verification.
  - **`android` / `generic`**: UDP mDNS wake-up (`5353`) + ICMP ping + OS neighbor table verification (skips iOS-only TCP `62078` probe to avoid wasted timeouts).
- Optional `tcp_port` override parameter in `async_probe_device()`.
- Strict Linux Neighbor Unreachability Detection (`ip neigh` states `REACHABLE` / `PERMANENT`, `/proc/net/arp` fallback) plus macOS `arp -n` fallback for local testing.
- Monotonic `consider_home` grace period to prevent false `not_home` transitions during brief Wi-Fi sleep cycles.
- Strict input validation (`validate_ipv4`, `normalize_mac`) and subprocess timeout cleanup (`_terminate_process`).
- UI-based `ConfigFlow` and `OptionsFlow` with English and Italian translations.
- Standalone `scripts/live_probe.py` utility and unit test suite.
- GitHub Actions workflows for CI (byte-compile, `pytest` + coverage, Hassfest, HACS validation) and automated GitHub Releases on `v*` tags.
