# LAN Device Presence

[![CI](https://github.com/christiandeldossi/lan_device_presence/actions/workflows/ci.yml/badge.svg)](https://github.com/christiandeldossi/lan_device_presence/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/christiandeldossi/lan_device_presence)](https://github.com/christiandeldossi/lan_device_presence/releases)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A **100% local LAN** presence detection Custom Integration for **Home Assistant (`2026.x`)**, supporting **iOS**, **Android**, and **generic LAN devices** with zero GPS, mobile app, or cloud dependencies.

Built for **Home Assistant running on Linux or Docker (`network_mode: host`)**, ready for **HACS** as a Custom Repository with automatic update notifications via GitHub Releases.

---

## How It Works

Smartphones put their Wi-Fi radio into power-saving sleep and frequently ignore plain ICMP pings. On each scan cycle (`scan_interval`, default `20s`), the integration runs a lightweight multi-step probe tailored to the selected device profile:

1. **UDP mDNS wake-up (`5353`):** sends a minimal 12-byte UDP packet to port `5353` (mDNS/Bonjour) to nudge the Wi-Fi stack and trigger kernel neighbor resolution.
2. **Optional TCP probe (`62078` for `ios` profile):** opens a non-blocking TCP connection to the iOS `lockdownd` port (`1s` timeout). Both `SYN-ACK` and `RST` (`ConnectionRefused`) immediately confirm the device is awake on the LAN. On **`android`** and **`generic`** profiles this step is skipped by default to avoid wasted timeouts.
3. **ICMP fallback & OS neighbor table check:** runs a single `ping -c 1 -W 1` and inspects the Linux neighbor table (`ip neigh show to <ip>`, falling back to `/proc/net/arp`). Only confirmed NUD states (`REACHABLE` / `PERMANENT`) are treated as reachable, preventing false positives from `STALE` or `DELAY` entries.
4. **Monotonic `consider_home` grace period (default `180s`):** keeps the entity `home` during brief Wi-Fi sleep cycles and transitions to `not_home` only after the full grace period expires without a confirmed reply.

---

## Network Prerequisites

- **Home Assistant networking:** run Home Assistant on the same LAN subnet as your devices (for Docker, use `network_mode: host`).
- **Static IP / DHCP reservation:** assign a fixed IPv4 address to each device on your router.
- **Stable MAC address:** disable *Private Wi-Fi Address* (iOS) or *Randomized MAC* (Android) on your home SSID(s) so the DHCP reservation remains valid.

---

## Installation

### Option A — HACS (Custom Repository, recommended)

1. Open **HACS → Integrations → `⋮` (top right) → Custom repositories**.
2. Add `https://github.com/christiandeldossi/lan_device_presence` with category **Integration**.
3. Download **LAN Device Presence** and restart Home Assistant.

> **Note:** HACS supports **public** GitHub repositories only; it cannot authenticate against private repositories. If you keep a fork private, use manual installation or an authenticated `git pull` + `rsync` workflow.

### Option B — Manual Installation

Copy `custom_components/lan_device_presence` into your Home Assistant `/config/custom_components/` directory and restart Home Assistant.

---

## Configuration (UI Only)

1. Go to **Settings → Devices & Services → + Add Integration**.
2. Search for **LAN Device Presence**.
3. Fill in:
   - **Device name** (e.g. `iPhone Living Room`)
   - **Static IPv4 address** (e.g. `192.168.1.50`)
   - **Device profile** (`iOS`, `Android`, or `Generic LAN device`)
   - **Scan interval** (`10–300 s`, default `20 s`)
   - **Consider home grace period** (`30–3600 s`, default `180 s`)
4. Repeat for each additional device (1 config entry = 1 device).
5. Link the generated `device_tracker.<name>` entity to a `person.*` entity under **Settings → People**.

Use **Configure** on an existing entry to update the IP address, device profile, `scan_interval`, or `consider_home` without deleting the entity or losing its history.

---

## Diagnostic Attributes

Each `device_tracker.*` entity exposes:

| Attribute | Description |
|---|---|
| `ip_address` | Configured IPv4 address |
| `device_type` | Selected profile (`ios`, `android`, `generic`) |
| `raw_reachable` | Boolean result of the latest probe cycle |
| `detection_method` | Method that confirmed reachability (`tcp_open`, `tcp_rst`, `icmp_ping`, `ip_neigh`, `proc_arp`, `bsd_arp`, `none`) |
| `nud_state` | OS neighbor/ARP state (`REACHABLE`, `DELAY`, `STALE`, `FAILED`, etc.) |
| `last_seen` | ISO-8601 UTC timestamp of the last confirmed reply |
| `seconds_since_seen` | Seconds elapsed since the last confirmed reply |
| `consider_home` / `scan_interval` | Active timing configuration (seconds) |

---

## Security & Privacy

- **Zero external traffic:** no cloud calls or Internet access (`local_polling`).
- **Zero external Python dependencies.**
- **Strict input validation:** `validate_ipv4()` accepts only valid unicast IPv4 addresses (rejecting loopback, multicast, `0.0.0.0`, and reserved ranges), and `normalize_mac()` validates extracted MAC addresses.
- **Safe subprocess handling:** system commands (`ping`, `ip`, `arp`) are always invoked as argument arrays (never `shell=True`) and forcibly killed/reaped on timeout to prevent zombie processes.
- To report a vulnerability, see [SECURITY.md](SECURITY.md).

---

## Local Development & Verification

You can compile-check, run unit tests, measure coverage, and execute a live LAN probe locally **without installing Home Assistant**.

### 1. Byte-Compile Check

Verify that all Python modules compile without syntax errors:

```bash
cd lan_device_presence
python3 -m compileall -q custom_components tests scripts
```

Exit code `0` with no output means every module compiled cleanly.

### 2. Unit Tests

**Option A — Standard library only (no dependencies):**

```bash
python3 -m unittest discover -s tests -v
```

**Option B — Using `pytest` inside a virtual environment:**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install pytest pytest-cov
pytest -v
```

### 3. Code Coverage

With `pytest-cov` (shows line-by-line missing coverage for the core Home-Assistant-independent modules):

```bash
pytest --cov=custom_components/lan_device_presence/probe --cov=custom_components/lan_device_presence/const --cov-report=term-missing
```

Or check the entire package:

```bash
pytest --cov=custom_components/lan_device_presence --cov-report=term-missing
```

*(Alternative using `coverage` + `unittest`, including an HTML report in `htmlcov/index.html`:)*

```bash
pip install coverage
coverage run --source=custom_components/lan_device_presence -m unittest discover -s tests -v
coverage report -m
coverage html
```

> **Note:** `probe.py` and `const.py` have full unit test coverage without Home Assistant. Integration glue modules (`__init__.py`, `config_flow.py`, `coordinator.py`, `device_tracker.py`) report `0%` unless tested with `pytest-homeassistant-custom-component`.

### 4. Live LAN Probe

Test probing a real device on your local network:

```bash
python3 scripts/live_probe.py -v --type ios 192.168.1.50
python3 scripts/live_probe.py -v --type android 192.168.1.50
python3 scripts/live_probe.py -v --type generic 192.168.1.50
```

> **macOS vs Linux (Docker):**
> - On **macOS**, `live_probe.py` automatically uses `ping -W 1000` (ms) and falls back to `arp -n <ip>`.
> - On **Linux / Home Assistant Docker**, it uses `ping -W 1` (seconds) and Linux neighbor inspection (`ip neigh show to <ip>` with strict `REACHABLE`/`PERMANENT` check, falling back to `/proc/net/arp`).

---

## CI/CD & Releases (Automatic HACS Updates)

Two GitHub Actions workflows are included:

- **`.github/workflows/ci.yml`** (on push/PR to `main`):
  - byte-compile check (`compileall`);
  - `pytest` + coverage threshold (`>= 80%`) on Python `3.12` and `3.13`;
  - **Hassfest** validation (`home-assistant/actions/hassfest`);
  - **HACS** validation (`hacs/action`).
- **`.github/workflows/release.yml`** (on push of `v*` tags):
  - verifies `manifest.json` `version` matches the Git tag;
  - runs `compileall` and `pytest`;
  - publishes a **GitHub Release** with auto-generated release notes.

### Releasing a New Version

1. Update `version` in `custom_components/lan_device_presence/manifest.json` and update `CHANGELOG.md`.
2. Commit and push to `main`.
3. Tag and push the release:
   ```bash
   git tag v1.1.0
   git push origin v1.1.0
   ```
4. Once the Release workflow finishes, **HACS automatically detects the new version** and notifies Home Assistant via its `update.*` entity.

---

## License

Released under the [MIT License](LICENSE).
