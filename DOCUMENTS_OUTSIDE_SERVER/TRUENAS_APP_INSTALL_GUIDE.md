# DitakNet — TrueNAS SCALE Custom App installation

This guide installs DitakNet on TrueNAS SCALE 24.10 or newer as a **Custom
App / Install via YAML** deployment. It does not make DitakNet an official
TrueNAS catalog application. A normal GitHub repository does not automatically
appear under **Discover Apps**; official catalog inclusion requires a separate
accepted contribution to the TrueNAS Apps repository.

## Deployment model

TrueNAS should not clone the DitakNet repository or build the Dockerfile during
installation. The production path is:

1. GitHub Actions builds and validates the immutable release image for
   `linux/amd64` and `linux/arm64`.
2. GitHub Actions publishes the image to the public GHCR repository
   `ghcr.io/ditaknet-sudo/ditaknet`.
3. After a complete stable release, `.github/workflows/promote-ghcr-latest.yml`
   moves `latest` to that already-verified stable digest without rebuilding it.
4. TrueNAS pulls `ghcr.io/ditaknet-sudo/ditaknet:latest`.

The supplied YAML contains no `build:` section. Before installing, confirm that
the public `latest` tag exists and represents the intended stable release. Do
not use a failed or unpublished release tag.

For the one-time transition from the historical `latest` alias, merge these
repository changes, wait for the main quality gates to pass, then manually run
**Actions → Promote stable GHCR image to latest → Run workflow**. The workflow
cryptographically verifies the signed stable feed, requires a published
non-prerelease GitHub Release, verifies the amd64/arm64 index digest, and only
then moves `latest`. Future successful stable tag releases trigger it
automatically.

## Repository runtime inventory

| Item | DitakNet value |
| --- | --- |
| Image source | `Dockerfile` → GitHub Actions → public GHCR |
| Compose definitions | Root `docker-compose.yml`; TrueNAS definitions under `truenas/` |
| Container port | TCP `5833` |
| Web UI | `http://TRUENAS_IP:5833` |
| Liveness endpoint | `GET /health` |
| Critical state | `/app/data` — SQLite database, generated session key, runtime state |
| Backups | `/app/backups` |
| Application logs | `/app/logs` |
| Optional config | `/app/config`; an optional `runtime.env` placed here is read as `/app/config/runtime.env` |
| Plugins | `/app/plugins`; this path must remain writable even when no plugin is installed |

No password, API token, or manually supplied session secret is required for a
new installation. DitakNet creates a strong session signing key under
`/app/data` and initial administrator credentials are created in the first-run
web setup. Do not add placeholder passwords or fake secrets to the YAML.

The YAML explicitly supplies these non-secret runtime values:

- `TZ`, `APP_ENV`, `APP_HOST`, and `APP_PORT`;
- the SQLite `DATABASE_URL`;
- `DATA_DIR`, `BACKUP_DIR`, `LOG_DIR`, and `PLUGIN_DIR`;
- stable, signature-required update checks.

Change `TZ: Etc/UTC` to the appropriate IANA timezone, for example
`TZ: Asia/Yerevan`. Optional site-specific configuration can be placed in a
restricted `/app/config/runtime.env`, but environment secrets must never be
committed to GitHub or pasted into public support messages.

## 1. Prepare persistent storage

Replace `tank` below with the actual TrueNAS pool name. Create these datasets or
directories before installing the app:

```text
/mnt/tank/apps/ditaknet/data
/mnt/tank/apps/ditaknet/backups
/mnt/tank/apps/ditaknet/logs
/mnt/tank/apps/ditaknet/config
/mnt/tank/apps/ditaknet/plugins
```

The first four paths satisfy the requested data, backup, log, and config
persistence contract. The fifth path is also required because DitakNet validates
`PLUGIN_DIR` writability during startup.

DitakNet runs as the non-root identity `568:568`. In the TrueNAS dataset ACL
editor, grant UID/GID `568:568` read, write, and execute access to all five
paths. Keep access restricted to the app and administrators; do not use
world-writable permissions such as `chmod 777`.

The bind mounts use `create_host_path: false`. A missing or misspelled host path
therefore fails deployment instead of silently creating a root-owned directory.

## 2. Install through Apps

1. Open **Apps → Discover Apps**.
2. Select **Custom App** or open the overflow menu (**⋮**) and choose
   **Install via YAML**. UI wording varies slightly by TrueNAS release; choose
   the screen that accepts Docker Compose YAML.
3. Enter the application name `ditaknet` in the separate **Name** field.
4. Open [`truenas/ditaknet-compose.yaml`](../truenas/ditaknet-compose.yaml) and
   copy the complete YAML.
5. Paste it into the TrueNAS YAML editor.
6. Replace every `/mnt/tank/apps/ditaknet/...` source with the paths created on
   the actual pool.
7. Set `TZ` to the local IANA timezone.
8. Keep the port mapping as `5833:5833/tcp`. If TCP port `5833` is already in
   use on TrueNAS, stop the conflicting service or deliberately change only the
   host side, for example `15833:5833/tcp`; the standard installation uses
   port `5833`.
9. Save/install the app and wait for the workload health state to become
   healthy.

After a successful deployment, DitakNet appears under **Apps → Installed
Applications** with the name `ditaknet`. Select it there to see status,
workloads, ports, logs, edit, update, stop, and restart controls.

## 3. Verify the installation

From a browser on an allowed LAN device, open:

```text
http://TRUENAS_IP:5833
http://TRUENAS_IP:5833/health
```

Replace `TRUENAS_IP` with the TrueNAS LAN address. `/health` must return HTTP 200
and JSON containing:

```json
{"status": "healthy"}
```

Complete the first-run setup in the web UI. Create the administrator account
there; do not hardcode it in Compose. For deeper operational diagnosis,
`/health/deep` checks the database, schema, scheduler, and mounted data, backup,
and log paths.

## 4. View logs

For container output:

1. Open **Apps → Installed Applications**.
2. Select **ditaknet**.
3. Open **Workloads** and choose **View Logs** for the `ditaknet` container.

Rotating application and audit log files are also stored in the host dataset
mapped to `/app/logs`, normally:

```text
/mnt/tank/apps/ditaknet/logs
```

The Compose definition also limits Docker JSON logs to three 10 MiB files.

## 5. Update DitakNet

The `latest` tag is a controlled floating pointer. The promotion workflow moves
it only to the digest declared by the published stable release contract; it
does not build a new image or promote beta releases.

Before every update:

1. Create and validate a DitakNet backup.
2. Create a recursive TrueNAS snapshot of the DitakNet datasets.
3. Record the currently running image version and digest.

TrueNAS normally checks custom-app image digests for updates. When a new stable
digest is available:

1. Open **Apps → Installed Applications → ditaknet**.
2. Select **Update** when TrueNAS offers it. If the UI has not refreshed yet,
   run **Check for docker image updates**, then edit/redeploy the app without
   changing its storage paths.
3. Wait for the new container to become healthy.
4. Verify `/health`, `/health/deep`, login, monitoring state, backups, and logs.

`pull_policy: always` makes a recreate pull the current `latest` manifest. It
does not provide unattended in-container self-updates. For deterministic
rollback or incident recovery, use the recorded immutable SemVer/digest and
restore the matching pre-update state; never rely on a floating tag alone.

## Validation checklist

- [ ] TrueNAS can anonymously pull `ghcr.io/ditaknet-sudo/ditaknet:latest`.
- [ ] `ditaknet` appears under **Apps → Installed Applications**.
- [ ] The `ditaknet` container starts and reaches a healthy state.
- [ ] TCP port `5833` opens on the intended TrueNAS address.
- [ ] `http://TRUENAS_IP:5833/health` returns HTTP 200 with `status: healthy`.
- [ ] Database and configured state under `/app/data` persist after an app restart/redeploy.
- [ ] A test backup remains present under `/app/backups` after restart/redeploy.
- [ ] Application files under `/app/logs` are accessible to the intended TrueNAS administrators.
- [ ] `/app/config` remains mounted and an optional `runtime.env` survives restart/redeploy.
- [ ] `/app/plugins` is writable by `568:568`, allowing startup validation to pass.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Image pull denied | Confirm the GHCR package is public and the image name is exact |
| `manifest unknown` | `latest` has not been promoted; complete the successful stable GitHub Actions release/promotion first |
| Permission denied or unhealthy startup | Verify all five host paths exist and ACLs grant `568:568` access |
| Port `5833` unavailable | Find the conflicting TrueNAS service or change only the host-side port |
| UI opens but sessions reset | Confirm `/app/data` is the original persistent dataset and is writable |
| Backups fail | Check `/app/data` and `/app/backups` ACLs and available pool space |
| LAN discovery is incomplete | Validate bridge-mode DNS/ICMP first; host networking is a separate higher-exposure deployment choice |

This installation remains a TrueNAS **Custom App** until an upstream catalog
implementation is accepted and published by TrueNAS.
