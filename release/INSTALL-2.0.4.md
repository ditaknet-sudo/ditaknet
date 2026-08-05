# DitakNet 2.0.4 offline Docker install

Package: `ditaknet-2.0.4-linux-amd64.tar`

SHA-256:

`1ba285dac3508b81ba9f66e726b4245c38d976f87dd280cfafd0b1e6346a7e75`

## Existing server

1. Create and validate a DitakNet backup.
2. Stop the existing container without deleting its volumes.
3. Copy the image archive and the 2.0.4 `docker-compose.yml` to the server.
4. Verify the archive checksum.
5. Load and start the exact image:

```powershell
Get-FileHash .\ditaknet-2.0.4-linux-amd64.tar -Algorithm SHA256
docker load --input .\ditaknet-2.0.4-linux-amd64.tar
$env:DITAKNET_VERSION = "2.0.4"
docker compose up -d
```

Do not run `docker compose down -v` on an existing server; `-v` deletes its
persistent database, backups, logs, and plugins volumes.

## Fresh server

1. Load the archive.
2. On **Linux/TrueNAS**, start with host networking so setup sees the real LAN:

```bash
export DITAKNET_VERSION=2.0.4
docker compose -f docker-compose.yml -f docker-compose.host-network.yml up -d
```

3. On **Windows Docker Desktop** (bridge mode cannot see the Windows LAN), detect
   the host subnet first, then start:

```powershell
$env:DITAKNET_VERSION = "2.0.4"
powershell -ExecutionPolicy Bypass -File .\scripts\detect-host-subnets.ps1
docker compose up -d
```

Open `http://SERVER_IP:5833` and complete the setup wizard. The subnet step
should suggest your LAN (for example `192.168.x.0/24`), not Docker
`172.18.0.0/16`.

## Verification

```powershell
docker inspect --format "{{.Config.Image}}|{{.State.Health.Status}}|{{.RestartCount}}" ditaknet-monitoring
```

Expected image: `ghcr.io/ditaknet-sudo/ditaknet:2.0.4`; expected health:
`healthy`; expected restart count: `0`.
