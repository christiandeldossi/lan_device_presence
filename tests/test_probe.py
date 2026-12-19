"""Unit tests for LAN Device Presence probing, ARP parsing, and consider_home logic.

Compatible with both ``pytest`` and ``python3 -m unittest`` without requiring
Home Assistant to be installed locally.
"""

from __future__ import annotations

import ast
import asyncio
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parent.parent
COMP_DIR = REPO_ROOT / "custom_components" / "lan_device_presence"


def _load_integration_submodules():
    """Load const and probe modules without importing Home Assistant."""
    pkg_name = "lan_device_presence_testpkg"
    if pkg_name not in sys.modules:
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = [str(COMP_DIR)]
        sys.modules[pkg_name] = pkg

    loaded = {}
    for mod_short in ("const", "probe"):
        full_name = f"{pkg_name}.{mod_short}"
        if full_name in sys.modules:
            loaded[mod_short] = sys.modules[full_name]
            continue
        spec = importlib.util.spec_from_file_location(
            full_name, COMP_DIR / f"{mod_short}.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[full_name] = module
        spec.loader.exec_module(module)
        loaded[mod_short] = module

    return loaded["const"], loaded["probe"]


const, probe = _load_integration_submodules()


class TestValidateIpv4(unittest.TestCase):
    """Tests for IPv4 validation."""

    def test_valid_ipv4_and_whitespace(self) -> None:
        self.assertEqual(probe.validate_ipv4("192.168.1.50"), "192.168.1.50")
        self.assertEqual(probe.validate_ipv4("  192.168.1.100 \n"), "192.168.1.100")

    def test_invalid_ipv4(self) -> None:
        for bad in (
            "",
            "999.1.1.1",
            "192.168.1",
            "fe80::1",
            "iphone.local",
            "0.0.0.0",
            "127.0.0.1",
            "224.0.0.251",
            "240.0.0.1",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    probe.validate_ipv4(bad)


class TestNormalizeMac(unittest.TestCase):
    """Tests for MAC address validation and normalization."""

    def test_valid_mac_variants(self) -> None:
        self.assertEqual(
            probe.normalize_mac("AA:BB:CC:DD:EE:FF"), "aa:bb:cc:dd:ee:ff"
        )
        self.assertEqual(probe.normalize_mac("a:b:c:d:e:f"), "0a:0b:0c:0d:0e:0f")

    def test_invalid_mac_variants(self) -> None:
        for bad in (None, "", "00:00:00:00:00:00", "(incomplete)", "zz:bb:cc:dd:ee:ff", "aa:bb:cc"):
            with self.subTest(bad=bad):
                self.assertIsNone(probe.normalize_mac(bad))


class TestIpNeighParsing(unittest.TestCase):
    """Tests for Linux `ip neigh` parsing and NUD state handling."""

    def test_reachable_entry(self) -> None:
        output = "192.168.1.50 dev eth0 lladdr AA:BB:CC:DD:EE:FF REACHABLE\n"
        entry = probe.parse_ip_neigh_output(output, "192.168.1.50")
        self.assertIsNotNone(entry)
        assert entry is not None
        self.assertEqual(entry.mac_address, "aa:bb:cc:dd:ee:ff")
        self.assertEqual(entry.nud_state, "REACHABLE")
        self.assertTrue(entry.is_reachable)

    def test_permanent_entry(self) -> None:
        output = "192.168.1.50 dev ovs_eth0 lladdr 11:22:33:44:55:66 PERMANENT\n"
        entry = probe.parse_ip_neigh_output(output, "192.168.1.50")
        assert entry is not None
        self.assertTrue(entry.is_reachable)

    def test_delay_stale_probe_failed_incomplete_are_not_confirmed_reachable(self) -> None:
        cases = [
            ("192.168.1.50 dev eth0 lladdr aa:bb:cc:dd:ee:ff DELAY\n", "DELAY"),
            ("192.168.1.50 dev eth0 lladdr aa:bb:cc:dd:ee:ff STALE\n", "STALE"),
            ("192.168.1.50 dev eth0 lladdr aa:bb:cc:dd:ee:ff PROBE\n", "PROBE"),
            ("192.168.1.50 dev eth0  FAILED\n", "FAILED"),
            ("192.168.1.50 dev eth0  INCOMPLETE\n", "INCOMPLETE"),
        ]
        for output, expected_state in cases:
            with self.subTest(state=expected_state):
                entry = probe.parse_ip_neigh_output(output, "192.168.1.50")
                assert entry is not None
                self.assertEqual(entry.nud_state, expected_state)
                self.assertFalse(entry.is_reachable)

    def test_exact_ip_matching(self) -> None:
        output = "192.168.1.50 dev eth0 lladdr aa:bb:cc:dd:ee:ff REACHABLE\n"
        self.assertIsNone(probe.parse_ip_neigh_output(output, "192.168.1.5"))

    def test_zero_mac_not_reachable(self) -> None:
        output = "192.168.1.50 dev eth0 lladdr 00:00:00:00:00:00 REACHABLE\n"
        entry = probe.parse_ip_neigh_output(output, "192.168.1.50")
        assert entry is not None
        self.assertIsNone(entry.mac_address)
        self.assertFalse(entry.is_reachable)


class TestProcNetArpParsing(unittest.TestCase):
    """Tests for Linux `/proc/net/arp` fallback parsing."""

    SAMPLE_ARP = (
        "IP address       HW type     Flags       HW address            Mask     Device\n"
        "192.168.1.1      0x1         0x2         10:20:30:40:50:60     *        eth0\n"
        "192.168.1.50     0x1         0x2         AA:BB:CC:DD:EE:FF     *        eth0\n"
        "192.168.1.51     0x1         0x0         00:00:00:00:00:00     *        eth0\n"
    )

    def test_complete_arp_entry(self) -> None:
        entry = probe.parse_proc_net_arp(self.SAMPLE_ARP, "192.168.1.50")
        assert entry is not None
        self.assertEqual(entry.mac_address, "aa:bb:cc:dd:ee:ff")
        self.assertEqual(entry.nud_state, "COMPLETE")
        self.assertEqual(entry.source, "proc_arp")
        self.assertTrue(entry.is_reachable)

    def test_incomplete_arp_entry(self) -> None:
        entry = probe.parse_proc_net_arp(self.SAMPLE_ARP, "192.168.1.51")
        assert entry is not None
        self.assertIsNone(entry.mac_address)
        self.assertEqual(entry.nud_state, "INCOMPLETE")
        self.assertFalse(entry.is_reachable)

    def test_missing_ip(self) -> None:
        self.assertIsNone(probe.parse_proc_net_arp(self.SAMPLE_ARP, "192.168.1.200"))


class TestBsdArpParsing(unittest.TestCase):
    """Tests for macOS/BSD `arp -n` fallback parsing."""

    def test_complete_bsd_arp_normalizes_mac(self) -> None:
        output = "? (192.168.1.50) at a:bb:c:dd:ee:f on en0 ifscope [ethernet]\n"
        entry = probe.parse_bsd_arp_output(output, "192.168.1.50")
        assert entry is not None
        self.assertEqual(entry.mac_address, "0a:bb:0c:dd:ee:0f")
        self.assertEqual(entry.nud_state, "COMPLETE")
        self.assertEqual(entry.source, "bsd_arp")
        self.assertTrue(entry.is_reachable)

    def test_incomplete_bsd_arp(self) -> None:
        output = "? (192.168.1.50) at (incomplete) on en0 ifscope [ethernet]\n"
        entry = probe.parse_bsd_arp_output(output, "192.168.1.50")
        assert entry is not None
        self.assertIsNone(entry.mac_address)
        self.assertFalse(entry.is_reachable)

    def test_no_entry_bsd_arp(self) -> None:
        output = "192.168.1.50 (192.168.1.50) -- no entry\n"
        self.assertIsNone(probe.parse_bsd_arp_output(output, "192.168.1.50"))


class TestPresenceTrackerConsiderHome(unittest.TestCase):
    """Tests for PresenceTracker and `consider_home` grace period."""

    def test_not_home_on_startup_if_first_probe_fails(self) -> None:
        now = [1000.0]
        base_utc = datetime(2026, 4, 15, 12, 0, 0, tzinfo=timezone.utc)
        tracker = probe.PresenceTracker(
            "192.168.1.50",
            consider_home=180,
            monotonic_fn=lambda: now[0],
            utc_now_fn=lambda: base_utc,
        )

        state = tracker.update(
            probe.ProbeResult("192.168.1.50", reachable=False, nud_state="FAILED")
        )
        self.assertFalse(state.is_home)
        self.assertIsNone(state.last_seen_utc)
        self.assertIsNone(state.seconds_since_seen)

    def test_grace_period_and_transition_to_not_home_and_recovery(self) -> None:
        now = [1000.0]
        base_utc = datetime(2026, 4, 15, 12, 0, 0, tzinfo=timezone.utc)
        tracker = probe.PresenceTracker(
            "192.168.1.50",
            consider_home=180,
            monotonic_fn=lambda: now[0],
            utc_now_fn=lambda: base_utc + timedelta(seconds=now[0] - 1000.0),
        )

        # 1. Device seen at t=1000
        s1 = tracker.update(
            probe.ProbeResult(
                "192.168.1.50",
                reachable=True,
                mac_address="aa:bb:cc:dd:ee:ff",
                nud_state="REACHABLE",
                detection_method="tcp_rst",
            )
        )
        self.assertTrue(s1.is_home)
        self.assertTrue(s1.raw_reachable)
        self.assertEqual(s1.mac_address, "aa:bb:cc:dd:ee:ff")
        self.assertEqual(s1.seconds_since_seen, 0.0)

        # 2. Device enters iOS sleep; fails at t=1100 (100s < 180s) -> still home
        now[0] = 1100.0
        s2 = tracker.update(
            probe.ProbeResult(
                "192.168.1.50",
                reachable=False,
                mac_address=None,
                nud_state="STALE",
                detection_method="none",
            )
        )
        self.assertTrue(s2.is_home)
        self.assertFalse(s2.raw_reachable)
        # Retains last known MAC address
        self.assertEqual(s2.mac_address, "aa:bb:cc:dd:ee:ff")
        self.assertEqual(s2.seconds_since_seen, 100.0)

        # 3. Exactly at consider_home boundary t=1180 (180s >= 180s) -> not_home
        now[0] = 1180.0
        s3 = tracker.update(
            probe.ProbeResult(
                "192.168.1.50",
                reachable=False,
                nud_state="FAILED",
                detection_method="none",
            )
        )
        self.assertFalse(s3.is_home)
        self.assertEqual(s3.seconds_since_seen, 180.0)

        # 4. Device returns home at t=1500 -> immediately home again
        now[0] = 1500.0
        s4 = tracker.update(
            probe.ProbeResult(
                "192.168.1.50",
                reachable=True,
                mac_address="aa:bb:cc:dd:ee:ff",
                nud_state="REACHABLE",
                detection_method="ip_neigh",
            )
        )
        self.assertTrue(s4.is_home)
        self.assertEqual(s4.seconds_since_seen, 0.0)
        self.assertEqual(s4.last_seen_utc, base_utc + timedelta(seconds=500.0))


class TestAsyncProbing(unittest.TestCase):
    """Async tests for UDP mDNS wake, TCP 62078 probe, ping, and neighbor fallback."""

    def test_send_udp_mdns_wake_sends_packet(self) -> None:
        mock_sock = MagicMock()
        with patch.object(probe.socket, "socket", return_value=mock_sock):
            ok = probe.send_udp_mdns_wake("192.168.1.50")
        self.assertTrue(ok)
        mock_sock.setblocking.assert_called_once_with(False)
        mock_sock.sendto.assert_called_once_with(
            probe._MDNS_WAKE_PAYLOAD, ("192.168.1.50", 5353)
        )
        mock_sock.close.assert_called_once()

    def test_probe_tcp_rst_counts_as_awake(self) -> None:
        with patch.object(
            probe.asyncio,
            "open_connection",
            new=AsyncMock(side_effect=ConnectionRefusedError()),
        ):
            res = asyncio.run(probe.probe_tcp_port("192.168.1.50"))
        self.assertEqual(res, "tcp_rst")

    def test_async_probe_device_succeeds_via_tcp_rst_and_reads_mac(self) -> None:
        neighbor = probe.NeighborEntry(
            ip_address="192.168.1.50",
            mac_address="aa:bb:cc:dd:ee:ff",
            nud_state="REACHABLE",
            source="ip_neigh",
        )
        with (
            patch.object(probe, "send_udp_mdns_wake", return_value=True) as mock_udp,
            patch.object(
                probe, "probe_tcp_port", new=AsyncMock(return_value="tcp_rst")
            ),
            patch.object(
                probe, "probe_icmp_ping", new=AsyncMock(return_value=False)
            ) as mock_ping,
            patch.object(
                probe, "query_neighbor_table", new=AsyncMock(return_value=neighbor)
            ),
        ):
            result = asyncio.run(
                probe.async_probe_device("192.168.1.50", settle_delay=0)
            )

        mock_udp.assert_called_once_with("192.168.1.50")
        mock_ping.assert_not_called()
        self.assertTrue(result.reachable)
        self.assertEqual(result.detection_method, "tcp_rst")
        self.assertEqual(result.mac_address, "aa:bb:cc:dd:ee:ff")
        self.assertEqual(result.nud_state, "REACHABLE")

    def test_async_probe_device_falls_back_to_ip_neigh_reachable(self) -> None:
        neighbor = probe.NeighborEntry(
            ip_address="192.168.1.50",
            mac_address="aa:bb:cc:dd:ee:ff",
            nud_state="REACHABLE",
            source="ip_neigh",
        )
        with (
            patch.object(probe, "send_udp_mdns_wake", return_value=True),
            patch.object(probe, "probe_tcp_port", new=AsyncMock(return_value=None)),
            patch.object(probe, "probe_icmp_ping", new=AsyncMock(return_value=False)),
            patch.object(
                probe, "query_neighbor_table", new=AsyncMock(return_value=neighbor)
            ),
        ):
            result = asyncio.run(
                probe.async_probe_device("192.168.1.50", settle_delay=0)
            )

        self.assertTrue(result.reachable)
        self.assertEqual(result.detection_method, "ip_neigh")

    def test_async_probe_device_returns_unreachable_on_stale_or_failed(self) -> None:
        neighbor = probe.NeighborEntry(
            ip_address="192.168.1.50",
            mac_address="aa:bb:cc:dd:ee:ff",
            nud_state="DELAY",
            source="ip_neigh",
        )
        with (
            patch.object(probe, "send_udp_mdns_wake", return_value=True),
            patch.object(probe, "probe_tcp_port", new=AsyncMock(return_value=None)),
            patch.object(probe, "probe_icmp_ping", new=AsyncMock(return_value=False)),
            patch.object(
                probe, "query_neighbor_table", new=AsyncMock(return_value=neighbor)
            ),
        ):
            result = asyncio.run(
                probe.async_probe_device("192.168.1.50", settle_delay=0)
            )

        self.assertFalse(result.reachable)
        self.assertEqual(result.nud_state, "DELAY")
        self.assertEqual(result.detection_method, "none")

    def test_async_probe_device_rejects_invalid_ip(self) -> None:
        with self.assertRaises(ValueError):
            asyncio.run(probe.async_probe_device("127.0.0.1", settle_delay=0))

    def test_async_probe_android_skips_ios_tcp_probe(self) -> None:
        with (
            patch.object(probe, "send_udp_mdns_wake", return_value=True) as mock_udp,
            patch.object(
                probe, "probe_tcp_port", new=AsyncMock(return_value="tcp_rst")
            ) as mock_tcp,
            patch.object(probe, "probe_icmp_ping", new=AsyncMock(return_value=True)),
            patch.object(
                probe, "query_neighbor_table", new=AsyncMock(return_value=None)
            ),
        ):
            result = asyncio.run(
                probe.async_probe_device(
                    "192.168.1.50", device_type="android", settle_delay=0
                )
            )

        mock_udp.assert_called_once_with("192.168.1.50")
        mock_tcp.assert_not_called()
        self.assertTrue(result.reachable)
        self.assertEqual(result.detection_method, "icmp_ping")

    def test_async_probe_explicit_tcp_port_override_for_generic(self) -> None:
        with (
            patch.object(probe, "send_udp_mdns_wake", return_value=True),
            patch.object(
                probe, "probe_tcp_port", new=AsyncMock(return_value="tcp_open")
            ) as mock_tcp,
            patch.object(
                probe, "query_neighbor_table", new=AsyncMock(return_value=None)
            ),
        ):
            result = asyncio.run(
                probe.async_probe_device(
                    "192.168.1.50",
                    device_type="generic",
                    tcp_port=8080,
                    settle_delay=0,
                )
            )

        mock_tcp.assert_awaited_once_with("192.168.1.50", 8080, timeout=1.0)
        self.assertTrue(result.reachable)
        self.assertEqual(result.detection_method, "tcp_open")

    def test_terminate_process_kills_running_process(self) -> None:
        fake_proc = MagicMock()
        fake_proc.returncode = None
        fake_proc.wait = AsyncMock(return_value=-9)
        asyncio.run(probe._terminate_process(fake_proc))
        fake_proc.kill.assert_called_once()
        fake_proc.wait.assert_awaited_once()

    def test_query_neighbor_table_falls_back_to_proc_net_arp(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            arp_file = Path(tmpdir) / "arp"
            arp_file.write_text(
                TestProcNetArpParsing.SAMPLE_ARP, encoding="utf-8"
            )
            with patch.object(
                probe.asyncio,
                "create_subprocess_exec",
                new=AsyncMock(side_effect=FileNotFoundError()),
            ):
                entry = asyncio.run(
                    probe.query_neighbor_table("192.168.1.50", proc_arp_path=arp_file)
                )

        assert entry is not None
        self.assertEqual(entry.source, "proc_arp")
        self.assertTrue(entry.is_reachable)
        self.assertEqual(entry.mac_address, "aa:bb:cc:dd:ee:ff")


class TestIntegrationMetadataAndSyntax(unittest.TestCase):
    """Sanity checks on JSON metadata and Python syntax across all integration files."""

    def test_json_files_valid(self) -> None:
        json_files = [
            REPO_ROOT / "hacs.json",
            COMP_DIR / "manifest.json",
            COMP_DIR / "strings.json",
            COMP_DIR / "translations" / "en.json",
            COMP_DIR / "translations" / "it.json",
        ]
        for path in json_files:
            with self.subTest(file=path.name):
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertIsInstance(data, dict)

        manifest = json.loads((COMP_DIR / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["domain"], const.DOMAIN)
        self.assertTrue(manifest["config_flow"])
        self.assertEqual(manifest["iot_class"], "local_polling")
        self.assertEqual(manifest["requirements"], [])

    def test_all_python_files_parse_cleanly(self) -> None:
        for py_file in sorted(COMP_DIR.glob("*.py")):
            with self.subTest(file=py_file.name):
                source = py_file.read_text(encoding="utf-8")
                ast.parse(source, filename=str(py_file))

    def test_tracker_entity_enabled_by_default(self) -> None:
        source = (COMP_DIR / "device_tracker.py").read_text(encoding="utf-8")
        self.assertIn("_attr_entity_registry_enabled_default = True", source)


if __name__ == "__main__":
    unittest.main()
