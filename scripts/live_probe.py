#!/usr/bin/env python3
"""Quick local LAN probe utility for manual testing (no Home Assistant required).

Usage:
    python3 scripts/live_probe.py 192.168.1.50
    python3 scripts/live_probe.py -v --type android 192.168.1.50
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import logging
from pathlib import Path
import sys
import types

REPO_ROOT = Path(__file__).resolve().parent.parent
COMP_DIR = REPO_ROOT / "custom_components" / "lan_device_presence"


def _load_modules():
    pkg_name = "lan_device_presence_cli"
    pkg = types.ModuleType(pkg_name)
    pkg.__path__ = [str(COMP_DIR)]
    sys.modules[pkg_name] = pkg

    for name in ("const", "probe"):
        full = f"{pkg_name}.{name}"
        spec = importlib.util.spec_from_file_location(full, COMP_DIR / f"{name}.py")
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)
    return sys.modules[f"{pkg_name}.const"], sys.modules[f"{pkg_name}.probe"]


def main() -> int:
    const, probe = _load_modules()

    parser = argparse.ArgumentParser(description="Manual LAN presence probe")
    parser.add_argument("ip", help="Target IPv4 address (e.g. 192.168.1.50)")
    parser.add_argument(
        "--type",
        dest="device_type",
        choices=const.DEVICE_TYPES,
        default=const.DEFAULT_DEVICE_TYPE,
        help="Device profile (default: ios)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging",
    )
    args = parser.parse_args()

    if args.verbose:
        logging.basicConfig(level=logging.DEBUG, format="%(levelname)s: %(message)s")

    try:
        ip_address = probe.validate_ipv4(args.ip)
    except ValueError as err:
        print(f"Indirizzo IPv4 non valido: {err}", file=sys.stderr)
        return 2

    result = asyncio.run(
        probe.async_probe_device(ip_address, device_type=args.device_type)
    )
    print(f"Target IP:        {result.ip_address}")
    print(f"Device profile:   {args.device_type}")
    print(f"Reachable:        {result.reachable}")
    print(f"Detection method: {result.detection_method}")
    print(f"NUD state:        {result.nud_state}")
    print(f"MAC address:      {result.mac_address}")
    return 0 if result.reachable else 1


if __name__ == "__main__":
    raise SystemExit(main())
