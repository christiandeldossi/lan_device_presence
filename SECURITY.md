# Security Policy

## Scope

**LAN Device Presence** performs **100% local LAN** checks (`local_polling`):
- Zero outbound connections to the Internet or cloud services.
- Zero external Python package dependencies.
- All IPv4 addresses are strictly validated as unicast IPv4 before use with network sockets or system binaries (`ping`, `ip`, `arp`), rejecting loopback, multicast, unspecified, and reserved addresses.
- Subprocesses use argument arrays (never `shell=True`) and are forcibly terminated/reaped on timeout to prevent zombie processes.

## Reporting a Vulnerability

If you discover a security vulnerability, please **do not** open a public issue with exploit details.

Instead, report it privately via **GitHub Security Advisories** on this repository (*Security → Advisories → Report a vulnerability*). Please include:
- A concise description of the issue and potential impact.
- Steps to reproduce or a proof of concept.
- Your Home Assistant version and runtime environment (OS / Docker).

You can expect an initial response as soon as possible and a fix released via a tagged GitHub Release.
