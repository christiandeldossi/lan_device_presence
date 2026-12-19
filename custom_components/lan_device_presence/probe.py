"""Local LAN probing and presence tracking logic (zero Home Assistant dependencies).

Designed for Linux hosts and Docker containers using ``network_mode: host``
to reliably detect iPhones and smartphones on the local subnet without cloud or GPS.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import errno
import ipaddress
import logging
from pathlib import Path
import re
import socket
import sys
import time
from typing import Callable

from .const import (
    ARP_SETTLE_DELAY,
    DEFAULT_DEVICE_TYPE,
    DEVICE_TYPE_IOS,
    ICMP_PING_TIMEOUT,
    IOS_LOCKDOWN_PORT,
    IP_NEIGH_TIMEOUT,
    MDNS_PORT,
    NUD_CONFIRMED_STATES,
    PROC_ARP_COMPLETE_FLAG,
    TCP_PROBE_TIMEOUT,
    ZERO_MAC,
)

_LOGGER = logging.getLogger(__name__)

# Minimal 12-byte mDNS header (ID=0, Flags=0, 0 questions/answers).
# Lightweight and harmless; wakes iOS Wi-Fi radio and triggers Linux neighbor resolution.
_MDNS_WAKE_PAYLOAD = b"\x00" * 12

_MAC_PATTERN = re.compile(r"^[0-9a-f]{2}(?::[0-9a-f]{2}){5}$")


@dataclass(frozen=True)
class NeighborEntry:
    """Parsed neighbor/ARP entry for a single IPv4 address."""

    ip_address: str
    mac_address: str | None
    nud_state: str | None
    source: str  # "ip_neigh" or "proc_arp"

    @property
    def is_reachable(self) -> bool:
        """Return True if this entry proves active reachability."""
        if not self.mac_address or self.mac_address == ZERO_MAC:
            return False
        if self.source == "ip_neigh":
            return self.nud_state in NUD_CONFIRMED_STATES
        # /proc/net/arp fallback only exposes complete vs incomplete flags
        return self.nud_state == "COMPLETE"


@dataclass(frozen=True)
class ProbeResult:
    """Result of a single active LAN probe cycle."""

    ip_address: str
    reachable: bool
    mac_address: str | None = None
    nud_state: str | None = None
    detection_method: str = "none"


@dataclass(frozen=True)
class PresenceState:
    """Current smoothed presence state after applying ``consider_home``."""

    ip_address: str
    is_home: bool
    raw_reachable: bool
    mac_address: str | None
    nud_state: str | None
    detection_method: str
    last_seen_utc: datetime | None
    seconds_since_seen: float | None


def normalize_mac(raw_mac: str | None) -> str | None:
    """Validate and normalize a colon-separated MAC address, or return None."""
    if not raw_mac:
        return None
    parts = raw_mac.strip().lower().split(":")
    if len(parts) != 6:
        return None
    normalized = ":".join(part.zfill(2) for part in parts)
    if normalized == ZERO_MAC or not _MAC_PATTERN.match(normalized):
        return None
    return normalized


def validate_ipv4(value: str) -> str:
    """Validate and normalize a unicast LAN IPv4 address string.

    Rejects loopback, multicast, unspecified (0.0.0.0), and reserved addresses.
    Raises ``ValueError`` if ``value`` is not a valid unicast IPv4 address.
    """
    stripped = value.strip()
    addr = ipaddress.IPv4Address(stripped)
    if addr.is_unspecified or addr.is_multicast or addr.is_loopback or addr.is_reserved:
        raise ValueError(f"Address {addr} is not a valid LAN unicast IPv4 address")
    return str(addr)


async def _terminate_process(proc: asyncio.subprocess.Process) -> None:
    """Ensure a timed-out subprocess is killed and reaped (no zombies)."""
    if proc.returncode is not None:
        return
    try:
        proc.kill()
    except ProcessLookupError:
        return
    try:
        await asyncio.wait_for(proc.wait(), timeout=1.0)
    except (asyncio.TimeoutError, ProcessLookupError):
        pass


def parse_ip_neigh_output(output: str, target_ip: str) -> NeighborEntry | None:
    """Parse ``ip neigh show to <ip>`` output for ``target_ip``.

    Example lines:
      ``192.168.1.50 dev eth0 lladdr aa:bb:cc:dd:ee:ff REACHABLE``
      ``192.168.1.50 dev eth0  FAILED``
    """
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        tokens = line.split()
        if not tokens or tokens[0] != target_ip:
            continue

        mac_address: str | None = None
        if "lladdr" in tokens:
            idx = tokens.index("lladdr")
            if idx + 1 < len(tokens):
                mac_address = normalize_mac(tokens[idx + 1])

        nud_state = tokens[-1].upper() if len(tokens) >= 2 else None
        return NeighborEntry(
            ip_address=target_ip,
            mac_address=mac_address,
            nud_state=nud_state,
            source="ip_neigh",
        )
    return None


def parse_proc_net_arp(content: str, target_ip: str) -> NeighborEntry | None:
    """Parse Linux ``/proc/net/arp`` content for ``target_ip``.

    Format:
      IP address       HW type     Flags       HW address            Mask     Device
      192.168.1.50     0x1         0x2         aa:bb:cc:dd:ee:ff     *        eth0
    """
    lines = content.splitlines()
    for raw_line in lines[1:]:  # Skip header row
        tokens = raw_line.split()
        if len(tokens) < 4 or tokens[0] != target_ip:
            continue
        try:
            flags = int(tokens[2], 16)
        except ValueError:
            flags = 0

        mac_address = normalize_mac(tokens[3])
        is_complete = bool(flags & PROC_ARP_COMPLETE_FLAG) and mac_address is not None
        return NeighborEntry(
            ip_address=target_ip,
            mac_address=mac_address,
            nud_state="COMPLETE" if is_complete else "INCOMPLETE",
            source="proc_arp",
        )
    return None


def send_udp_mdns_wake(ip_address: str, port: int = MDNS_PORT) -> bool:
    """Send a lightweight UDP packet to port 5353 (mDNS/Bonjour) to wake iOS."""
    sock: socket.socket | None = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setblocking(False)
        sock.sendto(_MDNS_WAKE_PAYLOAD, (ip_address, port))
        return True
    except OSError as err:
        _LOGGER.debug("UDP mDNS wake to %s:%s failed: %s", ip_address, port, err)
        return False
    finally:
        if sock is not None:
            sock.close()


async def probe_tcp_port(
    ip_address: str,
    port: int = IOS_LOCKDOWN_PORT,
    timeout: float = TCP_PROBE_TIMEOUT,
) -> str | None:
    """Probe a TCP port on the device.

    Returns:
      - ``"tcp_open"`` if the TCP handshake succeeded (SYN-ACK).
      - ``"tcp_rst"`` if the device actively refused the connection (RST),
        which still proves the device's TCP/IP stack is awake on the LAN.
      - ``None`` on timeout or host/network unreachable.
    """
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(ip_address, port),
            timeout=timeout,
        )
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass
        return "tcp_open"
    except ConnectionRefusedError:
        return "tcp_rst"
    except asyncio.TimeoutError:
        return None
    except OSError as err:
        if err.errno == errno.ECONNREFUSED:
            return "tcp_rst"
        _LOGGER.debug("TCP probe to %s:%s error: %s", ip_address, port, err)
        return None


def parse_bsd_arp_output(output: str, target_ip: str) -> NeighborEntry | None:
    """Parse macOS/BSD ``arp -n <ip>`` output for ``target_ip``.

    Example lines:
      ``? (192.168.1.50) at aa:bb:cc:dd:ee:ff on en0 ifscope [ethernet]``
      ``? (192.168.1.50) at (incomplete) on en0 ifscope [ethernet]``
    """
    ip_token = f"({target_ip})"
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if ip_token not in line or " at " not in line:
            continue
        after_at = line.split(" at ", 1)[1].split()[0].lower()
        mac_address = normalize_mac(after_at)
        if mac_address is None:
            return NeighborEntry(
                ip_address=target_ip,
                mac_address=None,
                nud_state="INCOMPLETE",
                source="bsd_arp",
            )
        return NeighborEntry(
            ip_address=target_ip,
            mac_address=mac_address,
            nud_state="COMPLETE",
            source="bsd_arp",
        )
    return None


async def probe_icmp_ping(ip_address: str, timeout: int = ICMP_PING_TIMEOUT) -> bool:
    """Send a single lightweight ICMP echo request via system ``ping``.

    Note: Linux (iputils/BusyBox) expects ``-W`` in seconds, whereas macOS/BSD
    ``ping`` expects ``-W`` in milliseconds.
    """
    validated_ip = validate_ipv4(ip_address)
    wait_arg = str(timeout * 1000) if sys.platform == "darwin" else str(timeout)
    proc: asyncio.subprocess.Process | None = None
    try:
        proc = await asyncio.create_subprocess_exec(
            "ping",
            "-c",
            "1",
            "-W",
            wait_arg,
            validated_ip,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(proc.wait(), timeout=timeout + 1.5)
        return proc.returncode == 0
    except FileNotFoundError:
        _LOGGER.debug("ping binary not available; skipping ICMP fallback")
        return False
    except asyncio.TimeoutError:
        if proc is not None:
            await _terminate_process(proc)
        _LOGGER.debug("ICMP ping to %s timed out", validated_ip)
        return False
    except OSError as err:
        _LOGGER.debug("ICMP ping to %s failed: %s", validated_ip, err)
        return False


async def query_neighbor_table(
    ip_address: str,
    proc_arp_path: Path = Path("/proc/net/arp"),
) -> NeighborEntry | None:
    """Inspect neighbor/ARP cache via ``ip neigh``, ``/proc/net/arp``, or BSD ``arp``."""
    validated_ip = validate_ipv4(ip_address)
    proc: asyncio.subprocess.Process | None = None
    try:
        proc = await asyncio.create_subprocess_exec(
            "ip",
            "neigh",
            "show",
            "to",
            validated_ip,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=IP_NEIGH_TIMEOUT)
        if proc.returncode == 0:
            return parse_ip_neigh_output(stdout.decode("utf-8", errors="ignore"), validated_ip)
    except FileNotFoundError:
        _LOGGER.debug("ip binary not found; falling back to %s", proc_arp_path)
    except asyncio.TimeoutError:
        if proc is not None:
            await _terminate_process(proc)
        _LOGGER.debug("ip neigh query for %s timed out", validated_ip)
    except OSError as err:
        _LOGGER.debug("ip neigh query for %s failed: %s", validated_ip, err)

    # Fallback 1: Linux /proc/net/arp
    try:
        if proc_arp_path.exists():
            content = proc_arp_path.read_text(encoding="utf-8", errors="ignore")
            return parse_proc_net_arp(content, validated_ip)
    except OSError as err:
        _LOGGER.debug("Reading %s failed: %s", proc_arp_path, err)

    # Fallback 2: macOS/BSD `arp -n <ip>` (useful for local development on macOS)
    if sys.platform == "darwin":
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                "arp",
                "-n",
                validated_ip,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=IP_NEIGH_TIMEOUT)
            if proc.returncode == 0:
                return parse_bsd_arp_output(
                    stdout.decode("utf-8", errors="ignore"), validated_ip
                )
        except asyncio.TimeoutError:
            if proc is not None:
                await _terminate_process(proc)
            _LOGGER.debug("BSD arp query for %s timed out", validated_ip)
        except (FileNotFoundError, OSError) as err:
            _LOGGER.debug("BSD arp query for %s failed: %s", validated_ip, err)

    return None


async def async_probe_device(
    ip_address: str,
    *,
    device_type: str = DEFAULT_DEVICE_TYPE,
    tcp_port: int | None = None,
    settle_delay: float = ARP_SETTLE_DELAY,
    tcp_timeout: float = TCP_PROBE_TIMEOUT,
) -> ProbeResult:
    """Run a full anti-standby LAN probe for a smartphone or LAN device.

    Sequence:
      1. Send UDP mDNS wake-up packet (port 5353).
      2. If ``device_type == "ios"`` (or an explicit ``tcp_port > 0`` is given),
         probe that TCP port (default ``62078``, iOS ``lockdownd``). SYN-ACK or
         RST confirms presence immediately. On ``android`` / ``generic`` profiles
         the TCP step is skipped by default to avoid wasted timeouts.
      3. If TCP did not confirm presence, send a single ICMP ping fallback.
      4. Query the OS neighbor table (Linux ``ip neigh`` / ``/proc/net/arp``,
         macOS ``arp -n``) to confirm reachability and extract the MAC address.
    """
    validated_ip = validate_ipv4(ip_address)

    # 1. UDP wake-up on mDNS port 5353
    send_udp_mdns_wake(validated_ip)

    # 2. Optional TCP probe (enabled by default only for iOS lockdownd port 62078)
    effective_tcp_port = (
        tcp_port
        if tcp_port is not None
        else (IOS_LOCKDOWN_PORT if device_type == DEVICE_TYPE_IOS else 0)
    )
    if effective_tcp_port > 0:
        tcp_result = await probe_tcp_port(
            validated_ip, effective_tcp_port, timeout=tcp_timeout
        )
        if tcp_result is not None:
            neighbor = await query_neighbor_table(validated_ip)
            return ProbeResult(
                ip_address=validated_ip,
                reachable=True,
                mac_address=neighbor.mac_address if neighbor else None,
                nud_state=neighbor.nud_state if neighbor else None,
                detection_method=tcp_result,
            )

    # 3. Lightweight ICMP fallback to trigger ARP/ICMP reply on sleeping devices
    ping_ok = await probe_icmp_ping(validated_ip, timeout=ICMP_PING_TIMEOUT)

    if settle_delay > 0 and not ping_ok:
        await asyncio.sleep(settle_delay)

    # 4. Inspect neighbor cache
    neighbor = await query_neighbor_table(validated_ip)

    if ping_ok:
        return ProbeResult(
            ip_address=validated_ip,
            reachable=True,
            mac_address=neighbor.mac_address if neighbor else None,
            nud_state=neighbor.nud_state if neighbor else None,
            detection_method="icmp_ping",
        )

    if neighbor is not None and neighbor.is_reachable:
        return ProbeResult(
            ip_address=validated_ip,
            reachable=True,
            mac_address=neighbor.mac_address,
            nud_state=neighbor.nud_state,
            detection_method=neighbor.source,
        )

    return ProbeResult(
        ip_address=validated_ip,
        reachable=False,
        mac_address=neighbor.mac_address if neighbor else None,
        nud_state=neighbor.nud_state if neighbor else None,
        detection_method="none",
    )


class PresenceTracker:
    """Tracks device presence with monotonic ``consider_home`` grace period."""

    def __init__(
        self,
        ip_address: str,
        consider_home: int,
        *,
        monotonic_fn: Callable[[], float] = time.monotonic,
        utc_now_fn: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._ip_address = ip_address
        self._consider_home = consider_home
        self._monotonic = monotonic_fn
        self._utc_now = utc_now_fn
        self._last_seen_mono: float | None = None
        self._last_seen_utc: datetime | None = None
        self._last_mac: str | None = None

    @property
    def consider_home(self) -> int:
        """Return the configured consider_home window in seconds."""
        return self._consider_home

    def update(self, probe: ProbeResult) -> PresenceState:
        """Apply a new ``ProbeResult`` and compute the smoothed ``PresenceState``."""
        now_mono = self._monotonic()

        if probe.mac_address:
            self._last_mac = probe.mac_address

        if probe.reachable:
            self._last_seen_mono = now_mono
            self._last_seen_utc = self._utc_now()
            return PresenceState(
                ip_address=self._ip_address,
                is_home=True,
                raw_reachable=True,
                mac_address=self._last_mac,
                nud_state=probe.nud_state,
                detection_method=probe.detection_method,
                last_seen_utc=self._last_seen_utc,
                seconds_since_seen=0.0,
            )

        if self._last_seen_mono is None:
            # Never seen since startup -> immediately not_home (no false home on boot)
            return PresenceState(
                ip_address=self._ip_address,
                is_home=False,
                raw_reachable=False,
                mac_address=self._last_mac,
                nud_state=probe.nud_state,
                detection_method=probe.detection_method,
                last_seen_utc=None,
                seconds_since_seen=None,
            )

        elapsed = max(0.0, now_mono - self._last_seen_mono)
        is_home = elapsed < self._consider_home
        return PresenceState(
            ip_address=self._ip_address,
            is_home=is_home,
            raw_reachable=False,
            mac_address=self._last_mac,
            nud_state=probe.nud_state,
            detection_method=probe.detection_method,
            last_seen_utc=self._last_seen_utc,
            seconds_since_seen=round(elapsed, 1),
        )
