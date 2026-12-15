"""OpenAPI 3.1 contract for the manager's versioned API (not proxy traffic)."""

from __future__ import annotations

import re

from ..play_protocol import (
    ACTION_NAMES,
    API_VERSION,
    BASE_PATH,
    MANAGER_IDENTITY,
    MANAGER_VERSION,
    MINIMUM_CLI_VERSION,
    SLUG_RE,
    ImageState,
    OperationStage,
    ServiceHealth,
    WorkspaceState,
)


def contract() -> dict:
    string = {"type": "string"}
    boolean = {"type": "boolean"}
    integer = {"type": "integer"}
    nullable_string = {"type": ["string", "null"]}
    obj = {"type": "object"}
    timestamp = {"type": "number", "minimum": 0, "description": "Unix time in seconds."}
    nullable_time = {**timestamp, "type": ["number", "null"]}
    slug = {**string, "pattern": SLUG_RE.pattern}
    slug_segment = SLUG_RE.pattern[1:-1]
    reference = {
        **string,
        "pattern": f"^{slug_segment}/{slug_segment}$",
        "description": "Canonical org/competition reference; reserved slugs are not accepted.",
    }
    action = {**string, "enum": sorted(ACTION_NAMES)}
    stage = {**string, "enum": [value.value for value in OperationStage]}
    status = {
        **string,
        "enum": [
            OperationStage.QUEUED.value,
            "running",
            OperationStage.COMPLETE.value,
            OperationStage.FAILED.value,
            OperationStage.CANCELLED.value,
            OperationStage.INTERRUPTED.value,
        ],
    }

    def ref(name):
        return {"$ref": f"#/components/schemas/{name}"}

    def array(item):
        return {"type": "array", "items": item}

    def model(properties, required=(), *, closed=False):
        schema = {**obj, "properties": properties}
        if required:
            schema["required"] = list(required)
        if closed:
            schema["additionalProperties"] = False
        return schema

    def enum(values):
        return {**string, "enum": [value.value for value in values]}

    operation_fields = {
        "id": string,
        "competition": reference,
        "action": action,
        "status": status,
        "stage": stage,
        "message": string,
        "created_at": timestamp,
        "updated_at": timestamp,
    }
    snapshot_fields = {
        **operation_fields,
        "options": obj,
        "result": {"anyOf": [ref("Competition"), {"type": "null"}]},
        "error": {"anyOf": [ref("Error"), {"type": "null"}]},
    }
    detail_fields = {**snapshot_fields, "events": array(ref("Event"))}
    summary_fields = {
        **operation_fields,
        "message": {**string, "maxLength": 2048},
        "started_at": {
            **nullable_time,
            "description": "Time of the first running stage event, or null if never started.",
        },
        "finished_at": {
            **nullable_time,
            "description": "Time of the terminal update, or null while queued or running.",
        },
        "duration": {
            "type": "number",
            "minimum": 0,
            "description": "Elapsed seconds since start, frozen at finish; zero if never started.",
        },
    }
    tail = {**integer, "minimum": 1, "maximum": 2000, "default": 80}

    schemas = {
        "Error": model(
            {
                "type": string,
                "message": string,
                "stage": nullable_string,
                "logs": {**array(string), "maxItems": 40},
            },
            ("type", "message", "stage", "logs"),
        ),
        "ErrorResponse": model({"error": ref("Error")}, ("error",)),
        "Info": model(
            {
                "identity": {**string, "const": MANAGER_IDENTITY},
                "manager_version": {**string, "const": MANAGER_VERSION},
                "api_version": {**integer, "const": API_VERSION},
                "minimum_cli_version": {**string, "const": MINIMUM_CLI_VERSION},
                "base_path": {**string, "const": BASE_PATH},
            },
            ("identity", "manager_version", "api_version", "minimum_cli_version", "base_path"),
        ),
        "Health": model({"status": {**string, "enum": ["healthy", "unhealthy"]}}, ("status",)),
        "Image": model(
            {
                "name": string,
                "state": enum(ImageState),
                "fallback": boolean,
                "fallback_source": nullable_string,
            },
            ("name", "state"),
        ),
        "Images": model({"notebook": ref("Image"), "proxy": ref("Image")}, ("notebook", "proxy")),
        "Competition": model(
            {
                "reference": reference,
                "organization": slug,
                "competition": slug,
                "title": string,
                "competitionStart": {
                    "type": ["number", "null"],
                    "description": "Judge competition start in Unix milliseconds, when known.",
                },
                "competitionEnd": {
                    "type": ["number", "null"],
                    "description": "Judge competition end in Unix milliseconds, when known.",
                },
                "workspace_state": enum(WorkspaceState),
                "image_state": enum(ImageState),
                "service_health": enum(ServiceHealth),
                "containers": {**integer, "minimum": 0},
                "workspace": nullable_string,
                "jupyter_url": nullable_string,
                "proxy_url": nullable_string,
                "images": ref("Images"),
                "image_fallback": boolean,
                "operation": ref("OperationSnapshot"),
                "explicit_stopped": boolean,
                "updated_at": timestamp,
            },
            ("reference",),
        ),
        "Event": model(
            {
                "sequence": {**integer, "minimum": 1},
                "stage": stage,
                "message": string,
                "created_at": timestamp,
            },
            ("sequence", "stage", "message", "created_at"),
        ),
        "OperationSnapshot": model(detail_fields, snapshot_fields),
        "Operation": model(detail_fields, detail_fields),
        "OperationFailure": model(
            {
                "type": {**string, "maxLength": 128},
                "message": {**string, "maxLength": 2048},
            },
            ("type", "message"),
            closed=True,
        ),
        "OperationSummary": model(
            {**summary_fields, "failure": ref("OperationFailure")}, summary_fields, closed=True
        ),
        "OperationsPage": model(
            {
                "operations": {**array(ref("OperationSummary")), "maxItems": 200},
                "next_offset": {
                    "type": ["integer", "null"],
                    "minimum": 1,
                    "maximum": 100000,
                    "description": "Offset of the next page, or null when no further page is available.",
                },
            },
            ("operations", "next_offset"),
            closed=True,
        ),
        "ActionOptions": model(
            {
                "gpu": {"type": ["boolean", "null"], "description": "Null or omitted selects GPU automatically."},
                "pull": {**string, "enum": ["always", "missing", "never"], "default": "missing"},
                "wait_timeout": {**integer, "minimum": 1, "default": 120},
                "force": boolean,
                "confirm_ref": reference,
            }
        ),
        "Accepted": model(
            {"operation_id": string, "operation": ref("OperationSnapshot")},
            ("operation_id", "operation"),
        ),
        "Credentials": model(
            {
                "access_token": {**string, "minLength": 1, "writeOnly": True},
                "refresh_token": {**string, "minLength": 1, "writeOnly": True},
                "username": string,
                "access_token_exp": nullable_time,
                "refresh_token_exp": nullable_time,
                "api_base_url": string,
            },
            ("access_token", "refresh_token"),
        ),
        "Login": model(
            {
                "username": {**string, "minLength": 1, "maxLength": 256},
                "password": {**string, "minLength": 1, "maxLength": 4096, "writeOnly": True},
            },
            ("username", "password"),
        ),
        "Adoption": model(
            {
                "organization": slug,
                "competition": slug,
                "reference": reference,
                "project": string,
                "container_id": string,
                "running": boolean,
                "workspace_kind": {**string, "enum": ["container-layer", "volume"]},
                "workspace_volume": string,
                "notebook_image": string,
                "proxy_image": string,
                "verified": boolean,
            },
            ("organization", "competition"),
        ),
        "SSEEvent": model(
            {
                "event": {**string, "enum": ["sync", "refresh"]},
                "data": {**obj, "maxProperties": 0},
                "retry": {**integer, "minimum": 0, "description": "Reconnect delay in milliseconds, sent at connection start."},
            },
            ("event", "data"),
            closed=True,
        ),
        "LogLine": model(
            {
                "line": {**string, "maxLength": 8192},
                "tail_count": {
                    **integer,
                    "minimum": 0,
                    "maximum": 200,
                    "description": (
                        "Optional on the first record only. Number of initial snapshot lines, "
                        "including the first record if positive. Zero means the first record is live."
                    ),
                },
            },
            ("line",),
        ),
    }
    paths = {}
    path_parameters = {"org": slug, "competition": slug, "action": action}
    error_content = {"application/json": {"schema": ref("ErrorResponse")}}

    def operation(
        path, method, summary, schema, *, description=None, body=None, public=False,
        browser_only=False, code="200", query=(), errors=(), stream=None,
    ):
        parameters = [
            {"name": name, "in": "path", "required": True, "schema": path_parameters.get(name, string)}
            for name in re.findall(r"\{(\w+)\}", path)
        ]
        parameters.extend(
            {"name": name, "in": "query", "required": False, "schema": spec}
            for name, spec in query
        )
        mutation = method not in {"get", "head"}
        security = []
        if not public:
            if not browser_only:
                security.append({"cliBearer": []})
            session = {"browserSession": []}
            if mutation:
                session["csrfHeader"] = []
                parameters.append({
                    "name": "Origin",
                    "in": "header",
                    "required": browser_only,
                    "description": "Required for browser sessions and must match the configured manager origin.",
                    "schema": string,
                })
            security.append(session)

        success = {"schema": schema}
        media = "application/json"
        if stream is not None:
            stream_format, media, stream_item, example = stream
            success["example"] = example
        responses = {
            code: {
                "description": "Operation accepted or reused" if code == "202" else "Success",
                "content": {media: success},
            },
            "400": {"description": "Invalid Host or request", "content": error_content},
            "default": {"description": "Manager error", "content": error_content},
        }
        if not public:
            responses["401"] = {"description": "Authentication required", "content": error_content}
        if not public and mutation:
            responses["403"] = {"description": "Browser security check failed", "content": error_content}
        for error_code, reason in errors:
            responses[error_code] = {"description": reason, "content": error_content}
        if body is not None:
            responses["413"] = {"description": "JSON request exceeds 64 KiB", "content": error_content}

        value = {
            "operationId": method + "_" + re.sub(r"[^a-zA-Z0-9]+", "_", path).strip("_"),
            "summary": summary,
            "parameters": parameters,
            "security": security,
            "responses": responses,
        }
        if description is not None:
            value["description"] = description
        if body is not None:
            value["requestBody"] = {
                "required": not path.endswith("/actions/{action}"),
                "content": {"application/json": {"schema": body}},
            }
        if stream is not None:
            value["x-stream-format"] = stream_format
            value["x-stream-item-schema"] = ref(stream_item)
        paths.setdefault(path, {})[method] = value

    base = f"/api/v{API_VERSION}"
    operation(f"{base}/info", "get", "Manager identity and compatibility", ref("Info"), public=True)
    operation(
        f"{base}/health", "get", "Check manager state-store health", ref("Health"), public=True,
        description="Healthy means that the manager can read its state store, not that any competition service is running.",
    )
    health_responses = paths[f"{base}/health"]["get"]["responses"]
    health_responses["200"]["content"]["application/json"]["example"] = {"status": "healthy"}
    health_responses["503"] = {
        "description": "Manager state store is unavailable",
        "content": {"application/json": {"schema": ref("Health"), "example": {"status": "unhealthy"}}},
    }
    operation(f"{base}/openapi.json", "get", "This OpenAPI contract", obj, public=True)
    operation(
        f"{base}/competitions", "get", "List managed environments", model(
            {"competitions": array(ref("Competition")), "login_sync_required": boolean},
            ("competitions", "login_sync_required"),
        ),
        query=(
            ("cached", {**string, "enum": ["true", "false"], "description": "Use saved snapshots instead of runtime discovery."}),
            ("refresh", {**string, "enum": ["true", "false"], "description": "Also merge the Nitro competition catalogue."}),
        ),
    )
    scope = f"{base}/competitions/{{org}}/{{competition}}"
    operation(scope, "get", "Refresh one environment snapshot", ref("Competition"))
    operation(f"{scope}/images", "get", "Competition image availability", ref("Images"))
    operation(
        f"{scope}/open", "get", "Get stable browser routes for a running environment",
        model({"jupyter_url": string, "proxy_url": string}, ("jupyter_url", "proxy_url")),
        errors=(("409", "Environment is not running"),),
    )
    operation(
        f"{scope}/actions/{{action}}", "post", "Queue or reuse an active operation", ref("Accepted"),
        body=ref("ActionOptions"), code="202",
        description=(
            "An identical action and options reuse the active operation ID. Deleting a workspace "
            "requires confirm_ref equal to the exact competition reference or force=true."
        ),
        errors=(
            ("404", "Unknown action"),
            ("409", "Conflicting active operation or unconfirmed workspace deletion"),
        ),
    )
    operation(
        f"{scope}/logs", "get", "Read redacted recent logs",
        model({"logs": string, "tail": tail}, ("logs", "tail")),
        query=(("tail", {**tail, "description": "Requested number of lines, clamped to 1–2000."}),),
    )
    operation(
        f"{scope}/logs/follow", "get", "Follow redacted logs", string,
        description="The stream starts with up to 200 recent lines and then follows new output. Each LF-terminated record is one JSON object.",
        stream=("ndjson", "application/x-ndjson", "LogLine", '{"line":"Service starting"}\n{"line":"Service ready"}\n'),
    )
    operation(
        f"{base}/events", "get", "Watch dashboard invalidations", string,
        description=(
            "A sync event is sent on connection, then refresh events after state changes. "
            "The data field contains an empty JSON object. Keepalive comments are not events."
        ),
        stream=("sse", "text/event-stream", "SSEEvent", "retry: 2000\nevent: sync\ndata: {}\n\nevent: refresh\ndata: {}\n\n: keepalive\n\n"),
    )
    operation(
        f"{base}/operations", "get", "List redacted operation summaries", ref("OperationsPage"),
        description="Newest creation time first, with descending operation ID as the tie-breaker.",
        query=(
            ("limit", {**integer, "minimum": 1, "maximum": 200, "default": 50}),
            ("offset", {**integer, "minimum": 0, "maximum": 100000, "default": 0}),
            ("competition", reference),
            ("status", status),
            ("action", action),
        ),
    )
    operation(
        f"{base}/operations/{{operation_id}}", "get", "Get operation detail and sequenced events", ref("Operation"),
        errors=(("404", "Operation not found"),),
    )
    operation(
        f"{base}/operations/{{operation_id}}/cancel", "post", "Cancel an exact operation", ref("Operation"),
        description="A terminal operation is returned unchanged.",
        errors=(("404", "Operation not found"),),
    )
    synchronization = model({"synchronized": boolean}, ("synchronized",))
    operation(
        f"{base}/credentials", "put", "Synchronize Nitro tokens (never returned)", synchronization,
        body=ref("Credentials"),
    )
    operation(f"{base}/credentials", "delete", "Remove manager Nitro credentials only", synchronization)
    operation(
        f"{base}/login", "post", "Connect a Nitro account",
        model({"authenticated": boolean, "username": string}, ("authenticated", "username")),
        body=ref("Login"),
        errors=(("401", "Manager authentication required or Nitro login refused"), ("502", "Nitro login unavailable or returned unusable credentials")),
    )
    operation(
        f"{base}/logout", "post", "Expire the requesting LAN browser session only",
        model({"logged_out": boolean}, ("logged_out",)), browser_only=True,
        errors=(("403", "Not a LAN browser session or browser security check failed"),),
    )
    operation(
        f"{base}/legacy-adoptions", "post", "Register sanitized legacy migration manifests",
        model({"adopted": {**integer, "minimum": 0, "maximum": 500}}, ("adopted",)),
        body=model({"manifests": {**array(ref("Adoption")), "maxItems": 500}}, ("manifests",)),
        description="Invalid entries are skipped; the count is of records stored, not migrated workspaces.",
    )

    return {
        "openapi": "3.1.0",
        "info": {
            "title": "NAIJ Play Manager API",
            "version": MANAGER_VERSION,
            "description": (
                f"API v{API_VERSION}. Every route requires an allowed Host. "
                "The CLI uses bearer authentication. Browser mutations require a session, "
                "a same-origin Origin header, and CSRF. Dashboard pages and competition proxy traffic "
                "are outside this contract."
            ),
        },
        "servers": [{"url": BASE_PATH}],
        "paths": paths,
        "components": {
            "schemas": schemas,
            "securitySchemes": {
                "cliBearer": {"type": "http", "scheme": "bearer"},
                "browserSession": {"type": "apiKey", "in": "cookie", "name": "naij_manager_session"},
                "csrfHeader": {"type": "apiKey", "in": "header", "name": "X-CSRF-Token"},
            },
        },
    }
