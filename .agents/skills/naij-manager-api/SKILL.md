---
name: naij-manager-api
description: Develop and test the aiohttp Nitro Play manager API and dashboard. Use for app.py, SQLite manager state, operation receipts/history/cancellation, SSE or NDJSON streams, HTTP and WebSocket reverse proxies, OpenAPI, browser authentication, CSRF, Host/Origin checks, and manager client compatibility.
---

# NAIJ manager API

Read `docs/play-manager.md` and `docs/play-manager.openapi.json` first. The manager runs in a container but exposes a local authenticated application.

- `src/nitro_ai_judge_cli/manager/app.py`: aiohttp handlers, dashboard, operation coordination, reverse proxy.
- `manager/store.py` within the same package: transactional SQLite state.
- `manager/openapi.py`: contract generator; `play_protocol.py` and `play_manager_client.py`: shared types and host client.
- `manager/backend.py`: runtime operations; use `naij-play-runtime` for engine changes.

## Preserve protocol and trust boundaries

- Use the existing API version and stable `/nitro/` base. Competition mutations return HTTP 202 operation receipts; preserve per-competition exclusion, same-action deduplication, conflict errors, cancellation semantics, recovery after interruption, and redacted operation history.
- Keep workspace state, service health, image state, and Judge schedule independent. A healthy manager does not prove a healthy competition.
- Preserve the bearer vs browser session distinction. Enforce existing Host checks, browser session/Origin/CSRF checks for mutations, cookie attributes, CSP and LAN TLS/login protections. Do not put credentials in URLs or relax checks to fix a local development failure.
- Preserve the Jupyter base-path prefix and strip only the stable proxy prefix when forwarding to the submission proxy. Exercise redirects, cookies, headers, REST and bidirectional WebSockets, including disconnects and errors.
- Preserve bounded/redacted log streams, event coalescing, cached-list semantics, and resource cleanup. Use asynchronous I/O and avoid bypassing the store's transaction boundaries.
- Keep Disconnect Nitro, CLI logout, and individual LAN browser logout independent.

## Verify

Use existing `aiohttp.test_utils.TestClient`/ `TestServer`, `FakeBackend`, temporary SQLite state, and loopback HTTP/WebSocket fixtures in `tests/test_manager.py`. For client changes also run `tests/test_play.py`.

```sh
python -m unittest discover -s tests -p 'test_manager*.py' -v
python -m unittest discover -s tests -p 'test_play*.py' -v
```

When changing the API contract, edit the standard-library generator and regenerate the checked-in JSON using the serialization format already asserted by the tests. Check route/schema parity, status codes, security requirements and streaming item schemas; update client/TUI/dashboard consumers and docs together. Do not add a runtime OpenAPI validation dependency. Check denied/unauthenticated requests as well as happy paths, using synthetic tokens and never logging their values.
