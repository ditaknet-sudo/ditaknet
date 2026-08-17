# DitakNet

DitakNet is a self-hosted monitoring server for local business networks,
devices, services, alerts, backups, and infrastructure visibility.

This directory is an upstream-ready contribution staging package for the
TrueNAS Community train. Keeping it in the DitakNet source repository does not
publish it to TrueNAS Discover. It must first be copied into
`ix-dev/community/ditaknet/` in a fork of `truenas/apps`, validated, reviewed,
and merged.

## Application contract

- Image: `ghcr.io/ditaknet-sudo/ditaknet:2.0.5`
- Web UI: TCP port `5833`
- Health check: `GET /health`
- Runtime identity: configurable non-root UID/GID, default `568:568`
- Persistent paths: `/app/data`, `/app/backups`, `/app/logs`, `/app/config`,
  and `/app/plugins`
- Root filesystem: read-only, with a writable `/tmp` tmpfs
- Restart policy: `unless-stopped` through the TrueNAS app library default

`/app/config/runtime.env` is optional. No password, license, trial, payment,
activation, or manually supplied application secret is required for a fresh
installation. DitakNet generates its session signing key under `/app/data`, and
the administrator account is created in the first-run web setup.

The Plugins storage entry is intentional. DitakNet write-checks its configured
plugin directory during production startup, so omitting `/app/plugins` while
using a read-only root filesystem prevents the service from starting.

## Advanced discovery

The standard configuration adds no Linux capability. Enabling **Advanced
Network Discovery / ICMP** adds only `NET_RAW`, which improves reliable ICMP
operation on hosts that restrict unprivileged ping. The app can still start and
perform TCP, HTTP, ARP-table, DHCP, and router-assisted discovery when this is
disabled. `NET_RAW` does not place the container on the host LAN's Layer-2
segment and does not by itself provide host-network visibility.

## Storage guidance

TrueNAS-managed ixVolumes are the install-form default. For production Host
Path datasets, grant the selected run-as UID/GID read, write, and execute access
through the TrueNAS ACL editor. Do not use world-writable permissions.

Project: https://github.com/ditaknet-sudo/ditaknet
