# DitakNet TrueNAS Community App submission guide

## Outcome and scope

DitakNet is prepared as an official-style TrueNAS Community App contribution,
but it is **not yet available in TrueNAS Discover**. The source package in this
repository is only a staging copy. Normal catalog visibility begins only after
the corresponding contribution is accepted, merged, and published by the
official [`truenas/apps`](https://github.com/truenas/apps) catalog.

The staged contribution is located at:

```text
truenas-official-catalog/ix-dev/community/ditaknet/
```

Do not copy this directory into an arbitrary catalog repository and describe
that as an official release. Use it as the source for a pull request to the
official repository.

## Why DitakNet is not in Discover today

At the validation snapshot on 2026-08-17, the official repository did not have
an `ix-dev/community/ditaknet` app. A folder in the DitakNet source repository
does not update the catalog downloaded by TrueNAS systems. The official app
must pass TrueNAS review, be merged to `truenas/apps`, and reach the published
catalog before Discover can return it.

Until that happens, operators can install DitakNet as a **Custom App** or with
**Install via YAML**. That deployment appears under **Installed Applications**;
it does not make DitakNet a normal Discover search result. See the existing
[`TRUENAS_APP_INSTALL_GUIDE.md`](TRUENAS_APP_INSTALL_GUIDE.md) for that path and
the official [Custom App instructions](https://apps.truenas.com/managing-apps/installing-custom-apps/).

## Custom App versus catalog app

| Deployment | Source | Install experience | Discover visibility |
| --- | --- | --- | --- |
| Custom App / Install via YAML | Operator-supplied image settings or Compose YAML | Manually maintained by the operator | No |
| Official Community App | Accepted entry in `truenas/apps` | Native questions form, catalog metadata, tests, and upgrades | Yes, after merge and catalog publication |

Both methods pull a prebuilt container image. TrueNAS must not build DitakNet
from its GitHub source during installation.

## Release image contract

The staged contribution targets the immutable release tag:

```text
ghcr.io/ditaknet-sudo/ditaknet:2.0.5
```

The `2.0.5` tag must complete the existing release workflow before the
contribution is submitted or installed. At the initial assessment on
2026-08-17, the last verified public release was `2.0.4`; both `2.0.4` and
`latest` resolved to the same multi-architecture index:

```text
sha256:c98bef518e5c04b18646f93825751eb1dd584e5187cb4684165a9f9ccae1ad5a
```

Its platform manifests are:

- `linux/amd64`: `sha256:d5d22aee5dc8119d110995db755d19e93e1e96a9b7396eeab12c22782d53e89b`
- `linux/arm64`: `sha256:5645ed924b2e893d68310831d85d4489600d057f7be0c6899ca3207455d876f7`

Registry and release evidence:

- [Public GHCR package](https://github.com/ditaknet-sudo/ditaknet/pkgs/container/ditaknet)
- [DitakNet v2.0.4 release](https://github.com/ditaknet-sudo/ditaknet/releases/tag/v2.0.4)
- [Successful release publication workflow](https://github.com/ditaknet-sudo/ditaknet/actions/runs/31034318372)
- [Successful `latest` promotion workflow](https://github.com/ditaknet-sudo/ditaknet/actions/runs/31035379767)

Those digests are historical `2.0.4` evidence and must not be relabeled as
`2.0.5`. The catalog pins `2.0.5`; it does not deploy the mutable `latest`
alias. The repository already has release and promotion workflows, so no
duplicate GHCR workflow was added.

## Staged app files

```text
ix-dev/community/ditaknet/
  app.yaml
  ix_values.yaml
  questions.yaml
  README.md
  templates/
    docker-compose.yaml
    test_values/
      basic-values.yaml
      discovery-values.yaml
```

`discovery-values.yaml` is intentional. TrueNAS generates capability metadata
from all test configurations; the second case proves that `NET_RAW` is added
only when advanced ICMP discovery is selected.

The current runtime contract is:

- application version `2.0.5` and initial catalog revision `1.0.0`;
- TCP web port `5833` and liveness endpoint `GET /health`;
- non-root UID/GID `568:568` by default;
- a read-only root filesystem and writable `/tmp` tmpfs;
- persistent `/app/data`, `/app/backups`, `/app/logs`, `/app/config`, and
  `/app/plugins` storage;
- no fabricated password, license, trial, payment, activation, or application
  secret fields.

The fifth Plugins storage entry is required even though the original request
named four paths. Production startup write-checks `/app/plugins`; with a
read-only root filesystem, omitting that mount prevents DitakNet from starting.
`/app/config` is retained for an optional `runtime.env` and future configuration.

Advanced discovery defaults to disabled. Ordinary mode adds no capability and
still supports the web application plus TCP, HTTP, ARP-table, DHCP, and
router-assisted discovery. Enabling the advanced option grants only `NET_RAW`
for reliable ICMP/ping on restrictive hosts. It does not enable host networking
or guarantee same-Layer-2 visibility.

## Validation result

Validation used a clean clone of the official repository at commit
`7a272de0407ae21fda15e99addb09df66e79445d` on 2026-08-17, with official app
library `2.3.11` and hash
`874636814efb275e5276ea9d709b7cd665fed42bb1d50328e853d9253a2e1229`.
The live deployment checks used the then-current verified `2.0.4` image; the
only subsequent package change is the release pin to `2.0.5`, whose own image
is validated and published by the annotated-tag workflow before use.

| Check | Result |
| --- | --- |
| Official render, `basic-values.yaml` | Pass; no `NET_RAW` rendered |
| Official render, `discovery-values.yaml` | Pass; only `NET_RAW` added |
| Official live deploy, basic | Pass; container healthy and `/health` returned 200 |
| Official live deploy, discovery | Pass; container healthy and `/health` returned 200 |
| Permissions helper | Pass for all five persistent paths as UID/GID 568 |
| `apps_dev_charts_validate validate` | Pass |
| Official port validation | Pass; default port 5833 has no catalog conflict |
| Metadata generation | Blocked only by the missing TrueNAS CDN icon URL |

The staged `app.yaml` points to the real upstream SVG so the correct asset is
unambiguous. The metadata generator correctly rejects that non-TrueNAS URL.
The contributor guide requires an app reviewer to upload the attached icon to
`https://media.sys.truenas.net/apps/...`. Do not fabricate that final URL.

## Submission procedure

1. Read the current official
   [contributor guide](https://github.com/truenas/apps/blob/master/CONTRIBUTIONS.md)
   and PR template immediately before submitting; requirements can change.
2. Open the required issue in `truenas/apps` describing the new Community App.
3. Fork `truenas/apps`, branch from its current `master`, and clone the fork.
4. Copy the contents of
   `truenas-official-catalog/ix-dev/community/ditaknet/` into
   `ix-dev/community/ditaknet/` in that clone.
5. Attach the existing DitakNet SVG icon to the issue or pull request for the
   reviewer. The source asset is `truenas-catalog/icons/icon.svg`.
6. Run every test configuration with the repository's documented commands:

   ```bash
   ./.github/scripts/ci.py --app ditaknet --train community --test-file basic-values.yaml --render-only=true
   ./.github/scripts/ci.py --app ditaknet --train community --test-file discovery-values.yaml --render-only=true

   ./.github/scripts/ci.py --app ditaknet --train community --test-file basic-values.yaml
   ./.github/scripts/ci.py --app ditaknet --train community --test-file discovery-values.yaml

   ./.github/scripts/generate_metadata.py --app ditaknet --train community
   ./.github/scripts/port_validation.py
   apps_dev_charts_validate validate --path .
   ```

   Run these inside the tool environment described by the current contributor
   guide. Do not substitute invented validation commands.
7. Retain the `item.yaml` and pinned `templates/library/base_v2_3_11/` files
   generated by the official scripts in the contribution branch. Do not commit
   rendered test output or generated `trains/` changes.
8. After a reviewer provides the TrueNAS CDN asset URL, replace the staging icon
   URL in `app.yaml`, rerun both test cases and metadata generation, and commit
   all expected metadata changes. Metadata generation must leave no unexpected
   diff before approval.
9. Open the pull request against `truenas/apps:master`, link the required issue,
   include the validation results, image digest, and screenshots of a working
   install if requested.
10. Disclose the use of LLM-generated contribution content in the PR template.
    This package was prepared with an AI coding agent, so the truthful answer is
    **yes**.
11. Address review and CI feedback. A successful local render is not acceptance;
    wait for the pull request to be merged and for the published catalog to
    update.

## When it will appear in Discover

All of the following must occur:

1. the required issue and pull request are submitted;
2. the icon is uploaded to the TrueNAS media CDN and metadata is regenerated;
3. official CI and review pass;
4. the pull request is merged;
5. TrueNAS publishes the updated Community catalog; and
6. the target system has the Community train enabled and refreshes its catalog.

Until those conditions are met, the correct answer to “Is DitakNet in
Discover?” is **no**.

## Enable the Community train and refresh

Current TrueNAS Community Edition releases normally expose the Stable and
Community trains. In the Apps screen, open **Configuration** or **Settings**,
open **Preferred Trains**, enable **Community**, and save. The exact label can
vary by TrueNAS release; older screens may place the same choice under catalog
management.

Then open **Apps -> Discover Apps** and use **Refresh Catalog**. After the
official merge and catalog publication, search for **DitakNet**. If it is still
absent, confirm the Community train is enabled, refresh again, and check that
the upstream pull request has reached the published catalog rather than merely
being approved or merged.

The current Apps documentation describes the
[Discover workflow](https://apps.truenas.com/managing-apps/discovering-apps/).
Modern TrueNAS releases provide official catalog apps plus Custom App/YAML
installation; do not assume an arbitrary third-party catalog directory can be
added through the UI.
