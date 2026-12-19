"""Constants for the LAN Device Presence integration."""

from __future__ import annotations

DOMAIN = "lan_device_presence"

# Configuration keys
CONF_DEVICE_NAME = "name"
CONF_IP_ADDRESS = "ip_address"
CONF_DEVICE_TYPE = "device_type"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_CONSIDER_HOME = "consider_home"

# Supported device probe profiles
DEVICE_TYPE_IOS = "ios"
DEVICE_TYPE_ANDROID = "android"
DEVICE_TYPE_GENERIC = "generic"
DEVICE_TYPES = (DEVICE_TYPE_IOS, DEVICE_TYPE_ANDROID, DEVICE_TYPE_GENERIC)
DEFAULT_DEVICE_TYPE = DEVICE_TYPE_IOS

# Defaults (seconds)
DEFAULT_SCAN_INTERVAL = 20
DEFAULT_CONSIDER_HOME = 180

# Validation bounds (seconds)
MIN_SCAN_INTERVAL = 10
MAX_SCAN_INTERVAL = 300
MIN_CONSIDER_HOME = 30
MAX_CONSIDER_HOME = 3600

# Network probe parameters
MDNS_PORT = 5353
IOS_LOCKDOWN_PORT = 62078
TCP_PROBE_TIMEOUT = 1.0
ICMP_PING_TIMEOUT = 1
ARP_SETTLE_DELAY = 0.35
IP_NEIGH_TIMEOUT = 2.0

# Linux Neighbor Unreachability Detection (NUD) states that confirm active L2 reachability.
# Note: DELAY is excluded because Linux enters DELAY upon sending a packet to a STALE
# entry, before receiving any reply from the peer.
NUD_CONFIRMED_STATES = frozenset({"REACHABLE", "PERMANENT"})

# /proc/net/arp flag indicating a complete (resolved) ARP entry
PROC_ARP_COMPLETE_FLAG = 0x2
ZERO_MAC = "00:00:00:00:00:00"
