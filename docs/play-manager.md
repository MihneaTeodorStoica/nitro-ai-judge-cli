# Nitro Play manager architecture

## Boundary

NAIJ has one host-side container-runtime boundary: installing, updating,
starting, or uninstalling the manager container. It prefers a working local
Podman installation and falls back to Docker; an existing installation retains
its saved runtime. Competition commands and the Textual TUI call the
authenticated manager API and never invoke a host runtime for competition
state. The manager mounts the selected local API socket and includes the Docker
CLI plus Compose plugin, which also speaks Podman's Docker-compatible API. It
is not Docker-in-Docker.

The dashboard groups competitions by the Judge schedule: **Running** by
nearest deadline, **Future** by earliest start, and **Past** by most recent
end. Entries with no usable dates appear under **Schedule unavailable**.
The Workspace column still reports the separate local container state.

The default endpoint is `http://localhost:51123/nitro/`. Jupyter and the
submission proxy retain internal ports 8888 and 9000 but are not published.
The manager joins their shared external `naij-play` network and forwards:

- `/nitro/competitions/{org}/{competition}/jupyter/...` unchanged to Jupyter.
- `/nitro/competitions/{org}/{competition}/proxy/...` with only the stable
  `/proxy/` prefix removed.

The proxy supports request and response headers, redirects, cookies, REST,
terminals, and bidirectional WebSockets. Jupyter receives a manager-owned
configuration volume with its full stable base URL, forwarded-header trust,
and remote access enabled. The notebook image's entrypoint remains unchanged.

## GPU notebooks

Play probes the selected image as the notebook user through NVIDIA CDI
(`nvidia.com/gpu=all`), then Docker GPU requests. Contest, fallback and
local Colab notebooks use the GPU when available and CPU otherwise. This
does not select a remote Google accelerator or install ML packages.

`--gpu` requires access and `--no-gpu` skips detection. Start and restart
check again, preserving explicit settings saved by Play or Recreate since
3.3.2. If the device settings change, Play recreates containers and keeps
workspace files. Older saved notebooks default to automatic selection.

**SELinux:** If normal probes fail and NVML reports insufficient permissions,
Play checks that the manager image has the same denial and that disabling
labeling fixes it. Only if the notebook also succeeds does Play start it
with `label=disable`. This reduces isolation for that GPU notebook, never
changes host policy, and does not apply to submission proxies or CPU notebooks.

To require SELinux labels, run
`NAIJ_GPU_ALLOW_UNLABELED=0 naij play manager update --yes` and restart the
notebooks. Use `1` to restore automatic selection. Older versions could not
distinguish an explicit `0` from their default. Set `0` again when upgrading
if you need strict labeling. The new manager remembers the choice.

## Host state and manager state

Private host configuration lives in `~/.naij/play-manager/` (or the selected
NAIJ state root):

- `manager.json`: atomic non-secret endpoint and image configuration.
- `compose.json`: JSON-compatible Compose configuration.
- `cli-api-token`: mode-0600 bearer credential exposed as a Compose secret.
- `dashboard-login-token`: mode-0600, present only for LAN mode.

Operational metadata, normalized Nitro credentials, adoption records,
operation events, and competition snapshots live transactionally in SQLite in
the private `naij-play-manager-state` volume. Manager restarts mark incomplete
operations interrupted, then reconstruct runtime truth from live container labels.
An explicit user stop is persisted and never auto-started.

## Runtime objects and ownership

Each competition has two services, a private project network, the shared Nitro
network, a `/home/jovyan` workspace volume, a proxy secret volume, and a
Jupyter-config volume. Unique aliases avoid collisions on the shared network.
Every new container, network, and volume has
`org.nitro-ai.naij.play.*` labels for owner, competition identity, role,
schema, API, and workspace. Destructive operations verify those labels first.
A verified adoption record is the sole exception for a legacy unlabeled
workspace volume, because container runtimes cannot add labels to an existing volume.

Compose files are generated and submitted with argument arrays. User values
never enter shell command strings. The fixed volume-population helper receives
content through stdin. New pulls prefer the official competition images:

- `nitroai/{org}_{competition}_notebook:latest`
- `nitroai/{org}_{competition}_judge-proxy:latest`

The [Nitro Docker Hub catalog](https://hub.docker.com/r/nitroai) also uses
the older `nitroai/{org}-{competition}-notebook:latest` and
`nitroai/{org}-{competition}-judge-proxy:latest` names. For each service,
Play tries the hyphenated name if the underscore name is missing or the
registry denies pull access. Only if both names fail that way does Play use
the shared fallback for that service. Explicit authentication failures,
network errors, and rate limits stop the pull. Play also reports any error
pulling the fallback itself.

The shared images are pinned by digest and built from the
[CLI maintainer's fork](https://github.com/MihneaTeodorStoica/contestant-jupyter-server):

- `ghcr.io/mihneateodorstoica/nitro-contestant-notebook`
- `ghcr.io/mihneateodorstoica/nitro-submission-proxy`

The notebook includes PyTorch, scikit-learn, CatBoost, XGBoost, and LightGBM.
It does not reproduce a contest-specific environment. The proxy does not
grant access to protected Judge files.

The `missing` and `never` pull policies reuse valid cached images, including
saved fallback pairs such as the Nitro IAITC test images from 3.2.0.
`never` does not pull.

GPU auto-detection, explicit require/disable modes, pull policies, proxy
environment variables, service capabilities, timeouts, and `/home/jovyan`
persistence remain part of the competition contract.

## Colab account storage

The Python 3.12 fallback notebook includes [JupyterLab Colab 0.2.0](https://github.com/MihneaTeodorStoica/jupyterlab-colab).
Contest-specific images keep their own package sets. Play mounts the same
`naij-play-colab-account` volume at `/home/jovyan/.config/jupyterlab-colab`
in every notebook, never in the submission proxy. The directory starts empty.
Play does not import desktop or workspace credentials. Runtime assignments,
sync history and files stay in each workspace.

**Trust every notebook that uses this manager.** Code in any of them can read,
replace or remove the Google credential in the shared directory. Deleting a
contest workspace does not erase it. To clear it, remove the Play containers
that use the volume, then remove `naij-play-colab-account` with the container
engine. The next notebook gets a new empty volume.

The isolated Nitro OAuth server cannot run the local-only Colab kernel.
After upgrading, stop and start older fallback notebooks once to remove the
incompatible launcher. To use Colab, save your work and run:

```sh
naij play stop ORG/COMP
naij play colab ORG/COMP
```

Keep the terminal open. The CLI starts the pinned fallback image separately,
mounts the stopped workspace at `/workspace`, and opens an authenticated
loopback JupyterLab in your desktop browser. It doesn't install host packages
or expose a container port. Select **Python (Google Colab)** and sign in.
The CLI forwards the Google browser callback to the extension. The saved
account is shared, but folder and hardware approval remain per workspace.

This container has internet access, not the contest network or submission
proxy. Only open trusted workspaces when contest rules permit it. Selected
files can be sent to Google, and remote changes can overwrite local files.
Don't start the contest notebook concurrently. Release runtimes in Lab
before pressing Ctrl+C. Then use `naij play start ORG/COMP` to return to Nitro.

## Operations and API

The checked-in [OpenAPI 3.1 contract](play-manager.openapi.json) is served at
`GET /nitro/api/v1/openapi.json` without credentials (Host validation still
applies). `manager/openapi.py` generates it using only the standard library;
unit tests validate the schema, checked-in copy, and registered route parity.
It describes bearer/session authentication, CSRF plus Origin requirements,
202 receipts, and error responses. Streaming routes specify SSE or NDJSON
framing with `x-stream-format` and link to the decoded event or line schema
with `x-stream-item-schema`. No runtime OpenAPI dependency is installed.

The log-follow stream sends up to 200 redacted recent lines before live output.
Its first NDJSON record may include `tail_count`, the number of lines in that
initial snapshot including the first record. A count of `0` means the first
record is live. Older managers omit the field; clients can display those lines
as they arrive. Each `line` is limited to 8,192 characters.

`GET /nitro/api/v1/operations` is authenticated and returns redacted summaries
ordered by newest creation time, with descending operation ID breaking ties.
Filters are `competition`, `action`, and `status`; `limit` is 1–200 and `offset`
is 0–100000. `next_offset` is `null` when no further page is available within
that bound. Summaries include creation and update timestamps, stage, elapsed
seconds, and bounded failure text, but no options, results, events, or logs.
Start and finish timestamps are `null` until those phases occur; elapsed time
is zero until an operation starts and stops increasing at its terminal update.
`naij play operations` exposes the filters; `naij play operation ID [--wait |
--cancel]` uses the exact operation ID.

Competition slugs must already be canonical lowercase Nitro slugs; invalid,
reserved, or ambiguous values are rejected. Every long action returns HTTP 202
and an operation UUID. Per-competition locking reuses identical active
operations and returns `competition_busy` for conflicts. SQLite retains
sequenced stage messages and bounded redacted failure logs.

API v1 exposes manager info/health, competition lists/details/images/open
routes, actions, logs and log following, operation snapshots/cancellation, and
credential synchronization. `GET /nitro/api/v1/events` streams a `sync` event
on connection, coalesced `refresh` invalidations, and 15-second keepalives.
`GET /nitro/api/v1/competitions?cached=true` skips Docker discovery and does not
contact Nitro unless `refresh=true` is also set. Info, health, and the contract
are public API routes. Health checks access to the manager state store, not the
health of each competition. The separate dashboard sign-in page is public, but
connecting a Nitro account through `/nitro/api/v1/login` requires manager
authentication. The other API routes accept the private CLI bearer or a browser
session, except browser logout, which is available only to LAN browser sessions.

The dashboard uses one event stream after its first load and silently fetches
the cached snapshot after invalidation. Manual Refresh remains the full Docker
and Nitro reconciliation. The manager also supervises `docker events` for
owned containers, networks, volumes, and expected image tags, coalesces event
bursts, and writes only semantic state changes.

## Security

Loopback mode validates Host, issues HttpOnly SameSite=Strict browser sessions,
requires CSRF plus same-origin checks for browser mutations, and emits CSP,
frame denial, MIME-sniffing, and referrer protections. API credentials are
never accepted in URLs. Sensitive headers and token-like log fields are
redacted before streaming or persistence.

Non-loopback binding additionally requires a TLS certificate, TLS key, and
absolute HTTPS public URL. It enables a separate dashboard login token and
per-peer login rate limiting. Installation prints an exposure warning.

**Disconnect Nitro** deletes only credentials stored in manager SQLite and
leaves CLI credentials and workspaces untouched. LAN-only `POST
/nitro/api/v1/logout` is CSRF-protected, expires only the requesting browser's
session cookie, and leaves other browser sessions active. Expired sessions and
invalid dashboard tokens return the token login page with a visible error.

## Installation, update, and recovery

Installation checks Podman first and Docker second, validates local API-socket
and Linux-container mode, rejects remote SSH/TCP endpoints, checks the selected
port's identity, pulls only a missing image without a fixed pull deadline,
writes configuration atomically, starts the manager, waits for health, verifies
identity/API/minimum CLI compatibility, synchronizes credentials, and submits
read-only legacy discovery.

An update saves the prior image and Compose bytes. If the replacement is not
healthy, it restores and starts the prior configuration. Uninstall runs Compose
down without deleting the private state volume, competition metadata, or
workspaces. Purge requires explicit force and removes only the labeled
manager-private SQLite volume.

Before command-line Play use, TUI launch, install, start, or restart, an older
exact-version image from the official manager repository is updated through
that rollback path. Current, newer, digest-pinned, local, and custom images are
left unchanged.

Legacy discovery examines only the known generated state root, whitelisted
`.env` fields, exact Compose project/service labels, and inspected mounts. The
manager lazily stops a verified old container on first use. It reuses an
existing volume unchanged or copies container-layer data into a labeled volume,
starts the separately named manager project, validates both stable routes, and
only then removes the old container/network. Failure removes newly labeled
objects and restarts the old container.

## Verification boundaries

Ordinary tests use fake manager clients/backends and `aiohttp` test utilities.
The reverse-proxy tests exercise prefixed HTTP, stripped proxy paths, and
bidirectional WebSockets against local test services. Opt-in Linux Docker tests
build and install the manager, verify its health and socket/secret wiring,
restart it, and verify uninstall preservation. Production Nitro images,
workspace persistence across real notebook recreation, legacy cutover, and
Docker Desktop behavior require separate environment-backed smoke tests; a
unit or local fake-service pass is not evidence for those contracts.
