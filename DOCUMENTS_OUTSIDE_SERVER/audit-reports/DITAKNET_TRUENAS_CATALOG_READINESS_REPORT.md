# DitakNet TrueNAS catalog readiness report

**Assessment date:** 2026-08-17

**Source baseline:** `c76048c` (`v2.0.4`)

**Prepared release target:** `2.0.5`

**Target:** official TrueNAS `community` train

**Overall result:** technically staged and deploy-validated; not yet eligible
for Discover visibility until the external submission steps are completed.

## Executive finding

DitakNet now has a production-quality official-style app source package. The
last verified public release image at the initial assessment (`2.0.4`) is
pullable for both AMD64 and ARM64, while the package is prepared to target the
new `2.0.5` release. Both the ordinary and advanced-discovery configurations
rendered and deployed successfully using the official TrueNAS tooling, and
DitakNet became healthy as non-root UID/GID 568 with a read-only root
filesystem.

DitakNet **cannot appear in TrueNAS Discover now**. It is absent from the
official `truenas/apps` source tree, no contribution has been accepted, and the
final TrueNAS-hosted icon URL can only be supplied through the upstream review
process. Local staging does not publish an app.

## Status summary

| Area | Status | Evidence or remaining action |
| --- | --- | --- |
| Official source entry | Not submitted | No `ix-dev/community/ditaknet` at the inspected official snapshot |
| App source package | Ready for PR staging | Created under `truenas-official-catalog/ix-dev/community/ditaknet/` |
| GHCR baseline | Ready | Public `2.0.4` multi-architecture image verified before the `2.0.5` release |
| GHCR release target | Prepared | `2.0.5` is published only by the annotated-tag workflow |
| Render validation | Pass | Basic and discovery values both render |
| Live deployment | Pass | Both configurations healthy; `/health` returned HTTP 200 |
| Schema/full validation | Pass | Official `apps_dev_charts_validate` exited successfully |
| Port validation | Pass | Port 5833 does not conflict with current defaults |
| Metadata generation | One external blocker | TrueNAS CDN icon URL must be assigned by a reviewer |
| Discover visibility | No | Requires upstream review, merge, and catalog publication |

## Repository audit

### Image and runtime

- Prepared application version is `2.0.5`.
- The container listens on `0.0.0.0:5833` and exposes `5833/tcp`.
- The image runs as non-root `568:568`.
- `GET /health` is an unauthenticated, inexpensive liveness endpoint suitable
  for the container health check. `GET /health/deep` performs dependency and
  writable-storage readiness checks.
- No environment variable or secret is mandatory for a fresh installation.
  DitakNet generates and persists its session key under `/app/data`, while the
  administrator is created through first-run setup.
- SQLite is the supported database contract; the catalog explicitly selects
  `sqlite:////app/data/ditaknet.db`.

### Persistent storage

The requested paths were `/app/data`, `/app/backups`, `/app/logs`, and
`/app/config`. Audit found one additional mandatory writable path:
`/app/plugins`.

DitakNet production startup creates and write-tests data, backups, logs, and
plugins. Since the catalog correctly uses a read-only root filesystem, omitting
the plugins mount causes startup to fail even on an installation that has not
added a plugin. The package therefore includes five storage questions and five
permission actions:

```text
/app/data
/app/backups
/app/logs
/app/config
/app/plugins
```

`/app/config` is optional at runtime but remains exposed because
`/app/config/runtime.env` is a supported configuration input and it was an
explicit requirement. TrueNAS-managed ixVolumes are the defaults; Host Path
users receive permission warnings.

### Network capability decision

`NET_RAW` is not required for startup, the UI, health checks, TCP/HTTP checks,
or every discovery path. DitakNet has safe TCP, ARP-table, DHCP, and
router-assisted fallbacks. It is useful to make ICMP/ping reliable on hosts
that restrict unprivileged ping.

The install form therefore defaults advanced discovery to `false`. The compose
template drops all capabilities in ordinary mode and conditionally restores
only `NET_RAW` when the operator enables advanced ICMP discovery. The form
warns about the privilege change. Host networking is not enabled or implied.

## GHCR assessment and release target

At the initial assessment, the verified package was anonymously readable as:

```text
ghcr.io/ditaknet-sudo/ditaknet:2.0.4
ghcr.io/ditaknet-sudo/ditaknet:latest
```

Both tags resolved on the assessment date to:

```text
sha256:c98bef518e5c04b18646f93825751eb1dd584e5187cb4684165a9f9ccae1ad5a
```

Platform manifests:

- AMD64: `sha256:d5d22aee5dc8119d110995db755d19e93e1e96a9b7396eeab12c22782d53e89b`
- ARM64: `sha256:5645ed924b2e893d68310831d85d4489600d057f7be0c6899ca3207455d876f7`

The updated catalog package pins the immutable `2.0.5` tag. The digest above is
historical `2.0.4` evidence and is not presented as a `2.0.5` digest. The
existing repository workflows build, test, scan, attest, publish, and promote
the new release after the exact annotated tag is pushed. No new or duplicate
publication workflow was necessary.

Evidence:

- [Public package](https://github.com/ditaknet-sudo/ditaknet/pkgs/container/ditaknet)
- [v2.0.4 release](https://github.com/ditaknet-sudo/ditaknet/releases/tag/v2.0.4)
- [Release workflow run](https://github.com/ditaknet-sudo/ditaknet/actions/runs/31034318372)
- [`latest` promotion run](https://github.com/ditaknet-sudo/ditaknet/actions/runs/31035379767)

## Files created

```text
truenas-official-catalog/ix-dev/community/ditaknet/app.yaml
truenas-official-catalog/ix-dev/community/ditaknet/ix_values.yaml
truenas-official-catalog/ix-dev/community/ditaknet/questions.yaml
truenas-official-catalog/ix-dev/community/ditaknet/README.md
truenas-official-catalog/ix-dev/community/ditaknet/templates/docker-compose.yaml
truenas-official-catalog/ix-dev/community/ditaknet/templates/test_values/basic-values.yaml
truenas-official-catalog/ix-dev/community/ditaknet/templates/test_values/discovery-values.yaml
DOCUMENTS_OUTSIDE_SERVER/TRUENAS_COMMUNITY_APP_SUBMISSION_GUIDE.md
DOCUMENTS_OUTSIDE_SERVER/audit-reports/DITAKNET_TRUENAS_CATALOG_READINESS_REPORT.md
```

The required six app files are present. One extra test file was added to cover
the conditional capability path. The staged package intentionally does not
hand-author `item.yaml` or the pinned library copy; the official contribution
scripts generate those, and their generated versions must be retained in the
upstream PR.

## Official validation record

Validation was run against a clean clone of `truenas/apps` at:

```text
commit: 7a272de0407ae21fda15e99addb09df66e79445d
date:   2026-08-17
lib:    2.3.11
hash:   874636814efb275e5276ea9d709b7cd665fed42bb1d50328e853d9253a2e1229
```

| Validation | Result | Material observation |
| --- | --- | --- |
| Official `ci.py`, basic render-only | Pass | `cap_drop: ALL`; no capability added |
| Official `ci.py`, discovery render-only | Pass | `NET_RAW` is the only added capability |
| Official `ci.py`, basic deploy | Pass | Healthy as 568:568 with five writable volumes |
| Official `ci.py`, discovery deploy | Pass | Healthy with conditional capability |
| `/health` probe | Pass | HTTP 200 and `status=healthy` |
| Permissions helper | Pass | All five ixVolumes corrected to 568:568 |
| Full catalog schema validation | Pass | Exit code 0 |
| Port validation | Pass | No port 5833 collision |
| Metadata generation | Expected fail | Non-CDN icon rejected |

The only metadata error is:

```text
invalid icon URL: must use https://media.sys.truenas.net/apps as base
```

This is not safely fixable by guessing a URL. The official
[contributor guide](https://github.com/truenas/apps/blob/master/CONTRIBUTIONS.md)
requires the contributor to attach or link the asset so a reviewer can upload
it to the TrueNAS media CDN. After the assigned URL replaces the real upstream
SVG URL in `app.yaml`, metadata generation must be rerun until it produces no
unexpected diff.

## Missing before official visibility

The original repository lacked a contribution-ready official source package.
That local gap is now addressed. The remaining items are external submission
state, not container or GHCR failures:

1. Open the required `truenas/apps` issue.
2. Create the contribution branch from current official `master`.
3. Copy the staged source package and run validation again at that new commit.
4. Attach the DitakNet icon and obtain the official TrueNAS CDN URL.
5. Regenerate and commit `item.yaml` plus the official pinned library files.
6. Disclose that an LLM helped generate the contribution.
7. Submit the pull request, pass CI/review, and obtain a merge.
8. Wait for the merged app to reach the published Community catalog.

## Final readiness answer

- **Ready to submit for review:** Yes. The TrueNAS CDN icon assignment remains
  an explicit step during that review.
- **Container release path ready:** Yes; the `2.0.5` image is created and
  verified by the annotated-tag release workflow, not fabricated in advance.
- **Official rendering and deployment ready:** Yes for both supported modes.
- **Visible in TrueNAS Discover now:** **No.**
- **Available meanwhile:** Custom App / Install via YAML only, appearing under
  Installed Applications rather than normal Discover catalog search.

See
[`TRUENAS_COMMUNITY_APP_SUBMISSION_GUIDE.md`](../TRUENAS_COMMUNITY_APP_SUBMISSION_GUIDE.md)
for the exact handoff workflow and current UI guidance.
