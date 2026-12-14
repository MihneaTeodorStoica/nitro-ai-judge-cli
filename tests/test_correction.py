from __future__ import annotations
import asyncio
import base64
import contextlib
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch, MagicMock
from urllib.parse import parse_qs, urlsplit
import zipfile

from nitro_ai_judge_cli import api, cli, completion, contests, diagnostics, state, submissions
from nitro_ai_judge_cli import json_output
from nitro_ai_judge_cli.transfers import CHUNK, Multipart, receive, atomic_copy
from nitro_ai_judge_cli.manager.openapi import contract
from nitro_ai_judge_cli.manager.app import create_app, operations
from nitro_ai_judge_cli.manager.store import ManagerStore
from nitro_ai_judge_cli.play_protocol import API_VERSION, BASE_PATH, MANAGER_IDENTITY, MANAGER_VERSION, MINIMUM_CLI_VERSION
from tests.test_manager import FakeBackend


class StreamingTests(unittest.TestCase):
    def test_large_receive_is_bounded_and_checks_truncation(self):
        class Response:
            chunk = b'x' * CHUNK

            def __init__(self, size): self.remaining = size
            def read(self, size):
                if not 0 < size <= CHUNK: raise AssertionError(size)
                value = self.chunk[:min(size, self.remaining)]
                self.remaining -= len(value)
                return value
        class Sink:
            count = 0
            def write(self, value):
                self.count += len(value)
                return len(value)
        sink = Sink()
        self.assertEqual(receive(Response(64*1024*1024), 200, {}, sink), b'')
        self.assertEqual(sink.count, 64*1024*1024)
        with self.assertRaisesRegex(OSError, 'Incomplete'):
            receive(Response(5), 200, {'Content-Length': '10'}, Sink())
        with self.assertRaisesRegex(OSError, 'Content-Length mismatch'):
            receive(Response(5), 200, {'Content-Length': '4'}, Sink())
        from nitro_ai_judge_cli.transfers import ERROR_LIMIT, RESPONSE_LIMIT
        self.assertEqual(len(receive(Response(2 * ERROR_LIMIT), 403, {})), ERROR_LIMIT)
        with self.assertRaisesRegex(OSError, 'Response too large'):
            receive(Response(RESPONSE_LIMIT + 1), 200, {})

    def test_successful_html_pages_are_not_truncated_to_error_preview_limit(self):
        body = b'<html>' + b'x' * (3*CHUNK)
        self.assertEqual(receive(io.BytesIO(body),200,{'Content-Type':'text/html'}), body)

    def test_multipart_is_replayable_and_chunked(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root, 'large.csv')
            with path.open('wb') as stream: stream.truncate(8*CHUNK)
            body = Multipart({'note': 'test'}, {'output': (str(path), 'text/csv')})
            first = list(body)
            self.assertTrue(all(len(part) <= CHUNK for part in first))
            self.assertEqual(sum(map(len, first)), body.length)
            self.assertEqual(list(body), first)
            path.write_bytes(b'changed')
            with self.assertRaisesRegex(OSError, 'changed'):
                list(body)

    def test_atomic_failure_preserves_existing_destination(self):
        class Broken(io.BytesIO):
            def read(self, size=-1): raise OSError('cancelled transfer')
        with tempfile.TemporaryDirectory() as root:
            target = Path(root, 'output')
            target.write_bytes(b'original')
            with self.assertRaises(OSError): atomic_copy(Broken(b'new'), str(target), force=True)
            self.assertEqual(target.read_bytes(), b'original')
            self.assertEqual([p.name for p in Path(root).iterdir()], ['output'])

    def test_redirect_replays_stream_and_errors_do_not_write_sink(self):
        from tests.test_api import _Response
        sink = io.BytesIO()
        with patch.object(api, '_open_once', side_effect=[_Response(307, b'', {'Location':'/next'}), _Response(200, b'abc')]) as opener:
            self.assertEqual(api.request('/first', base_url='https://example.test', output=sink)[0], 200)
        self.assertEqual(sink.getvalue(), b'abc')
        self.assertEqual(opener.call_count, 2)
        sink = io.BytesIO()
        with patch.object(api, '_open_once', return_value=_Response(404, b'error')):
            self.assertEqual(api.request('/missing', output=sink)[0], 404)
        self.assertEqual(sink.getvalue(), b'')

    def test_successful_http_envelopes_never_write_file_body(self):
        from tests.test_api import _Response

        class FragmentedResponse(_Response):
            def read(self, size=-1):
                return super().read(min(size, 3))

        cases = (
            (b'\xef\xbb\xbf  <HTML>login required</HTML>', {}),
            (b'anything', {'Content-Type': 'text/html; charset=utf-8'}),
            (b'{"statusCode":403,"message":"Denied"}', {'Content-Type': 'application/octet-stream'}),
            (b'{"error":"Denied"}', {}),
            (b'<?xml version="1.0"?><Error><Code>AccessDenied</Code></Error>', {}),
            (b'{}', {'Content-Type': 'application/problem+json'}),
        )
        for body, headers in cases:
            with self.subTest(body=body):
                sink = io.BytesIO()
                with patch.object(api, '_open_once', return_value=FragmentedResponse(200, body, headers)):
                    status, error, _ = api.request('/file', output=sink)
                self.assertEqual(status, 0)
                self.assertIn(b'instead of a task file', error)
                self.assertEqual(sink.getvalue(), b'')

    def test_raw_dispatch_sends_resolution_errors_only_to_stderr(self):
        for targets, expected in (([], "no task selected"), (["org/contest", "8"], "task '8' was not found")):
            with self.subTest(targets=targets):
                out, err = io.StringIO(), io.StringIO()
                with (
                    patch.object(cli, 'require_auth', return_value=({}, ('', ''), 'token')),
                    patch.object(cli, 'load_context', return_value={}),
                    patch.object(cli, 'load_tasks', return_value=[]),
                    contextlib.redirect_stdout(out),
                    contextlib.redirect_stderr(err),
                ):
                    code = cli.main(['download-data', '-c', 'train_data', '-o', '-', *targets])
                self.assertEqual(code, 1)
                self.assertEqual(out.getvalue(), '')
                self.assertIn(expected, err.getvalue())

    def test_raw_dispatch_fails_on_truncation_or_broken_pipe_without_alternate_body(self):
        from tests.test_api import _Response

        class ClosedPipe(io.BytesIO):
            def write(self, value):
                raise BrokenPipeError('closed pipe')

        class Stdout(io.StringIO):
            def __init__(self, sink):
                super().__init__()
                self.buffer = sink

        for sink, expected in ((io.BytesIO(), 'Content-Length mismatch'), (ClosedPipe(), 'closed pipe')):
            with self.subTest(expected=expected):
                out, err = Stdout(sink), io.StringIO()
                with (
                    patch.object(cli, 'require_auth', return_value=({}, ('', ''), 'token')),
                    patch.object(cli, 'load_context', return_value={}),
                    patch.object(cli, '_resolve_task_reference', return_value=('73', '1')),
                    patch.object(api, '_open_once', return_value=_Response(
                        200, b'partial', {'Content-Length': '20'},
                    )) as fetch,
                    contextlib.redirect_stdout(out),
                    contextlib.redirect_stderr(err),
                ):
                    code = cli.main(['download-data', '-c', 'train_data', '-o', '-', 'org/contest', '1'])
                self.assertEqual(code, 1)
                self.assertEqual(out.getvalue(), '')
                self.assertEqual(sink.getvalue(), b'' if isinstance(sink, ClosedPipe) else b'partial')
                self.assertIn(expected, err.getvalue())
                fetch.assert_called_once()


class JSONTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.env = patch.dict(os.environ, {'NAIJ_STATE_DIR': self.root.name})
        self.env.start(); self.addCleanup(self.env.stop)
        state.configure_state_dir(None)
        self.addCleanup(state.reset_state_paths)

    def invoke(self, words, *, validate_json=True):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = cli.main(words)
        if validate_json and out.getvalue():
            try: import jsonschema
            except ImportError: pass
            else:
                schema = json.loads((Path(__file__).parents[1]/'docs/json-output.schema.json').read_text())
                jsonschema.validate(json.loads(out.getvalue()), schema)
        return result, out.getvalue(), err.getvalue()

    def invoke_raw(self, words):
        binary_stdout, stderr = io.BytesIO(), io.StringIO()
        with io.TextIOWrapper(binary_stdout, encoding="utf-8") as stdout:
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = cli.main(words)
            stdout.flush()
            return code, binary_stdout.getvalue(), stderr.getvalue()

    def test_readonly_command_matrix(self):
        contest = {"organizationSlug": "org", "competitionSlug": "contest", "title": "Fixture Contest"}
        first = {"id": 73, "title": "First Task"}
        task = {"id": 101, "title": "Second Task", "statement": "Fixture statement"}
        item = {"id": "canonical-id", "username": "fixture", "state": "success"}
        complete = {**item, "_mode": "complete", "partialTaskScore": 82, "completeTaskScore": 96}
        state.save_state({"username": "fixture", "access_token": "fixture"})
        state.set_contest(contest)
        state.set_task(task)
        state.set_submission(complete)
        state.update_cache("contests", "all", [contest])
        state.update_cache("tasks", "org/contest", [first, task])
        state.update_cache("submissions", "org/contest/101", [{**item, "_mode": "partial"}, complete])

        manager = MagicMock()
        manager.info.return_value = {
            "identity": MANAGER_IDENTITY, "api_version": API_VERSION, "manager_version": MANAGER_VERSION,
            "minimum_cli_version": MINIMUM_CLI_VERSION, "base_path": BASE_PATH,
        }
        manager.health.return_value = {"status": "healthy"}
        snapshot = {
            "organization": "org", "competition": "contest", "reference": "org/contest",
            "image_state": "ready", "workspace_state": "running", "service_health": "healthy", "containers": 2,
            "workspace": "fixture-workspace", "image_fallback": False, "updated_at": 20,
            "images": {"notebook": {"name": "local/notebook", "state": "ready"},
                       "proxy": {"name": "local/judge-proxy", "state": "ready"}},
            "jupyter_url": "/nitro/competitions/org/contest/jupyter/",
            "proxy_url": "/nitro/competitions/org/contest/proxy/",
        }
        manager.competitions.return_value = [snapshot]
        manager.competition.return_value = snapshot
        operation = {"id": "fixture-op", "competition": "org/contest", "action": "play",
                     "status": "complete", "stage": "complete", "message": "Ready",
                     "created_at": 10, "updated_at": 20, "started_at": 12, "finished_at": 20, "duration": 8}
        manager.operation_history.return_value = {"operations": [operation], "next_offset": None}

        cases = [
            (["contests"], "contests", False), (["tasks"], "tasks", False), (["task"], "task", False),
            (["submissions"], "submissions", False), (["submission", "canonical-id"], "submission", False),
            (["use"], "use", False), (["ls"], "submissions", False), (["show"], "submission", False),
            (["ls", "--offline"], "submissions", True), (["show", "--offline"], "submission", True),
            (["play", "ls"], "play.ls", False), (["play", "status"], "play.status", False),
            (["play", "ps"], "play.ps", False), (["play", "operations"], "play.operations", False),
            (["play", "manager", "status"], "play.manager.status", False),
        ]
        with (
            patch.object(cli, "require_auth", return_value=({"username": "fixture"}, ("", ""), "fixture")),
            patch.object(contests, "load_competitions", return_value=[contest]),
            patch.object(contests, "load_tasks", return_value=[first, task]),
            patch.object(contests, "load_task_view", return_value={"task": task}),
            patch.object(submissions, "load_submissions", return_value=([item], 1)),
            patch.object(submissions, "load_submission", return_value=complete),
            patch.object(json_output.ManagerClient, "from_state", return_value=manager),
        ):
            for words, kind, cached in cases:
                with self.subTest(words=words):
                    code, output, error = self.invoke([*words, "--json"])
                    self.assertEqual(code, 0, error)
                    value = json.loads(output)
                    self.assertEqual((value["schema_version"], value["kind"], value["cached"]), (1, kind, cached))
                    if kind == "task":
                        self.assertEqual((value["data"]["id"], value["data"]["number"]), (101, 2))
                    elif kind == "tasks":
                        self.assertEqual([(row["id"], row["number"]) for row in value["data"]], [(73, 1), (101, 2)])
                    elif kind == "submission":
                        self.assertEqual(value["data"]["mode"], "complete")
                    elif kind in {"play.status", "play.ps"}:
                        self.assertEqual(value["data"]["workspace_state"], "running")
                        self.assertEqual(value["data"]["containers"], 2)
                    elif kind == "play.ls":
                        self.assertEqual(value["data"][0]["reference"], "org/contest")
                    elif kind == "play.operations":
                        self.assertEqual(value["data"]["operations"][0]["id"], "fixture-op")
        manager.competitions.assert_called_once_with()

    def test_json_play_refuses_other_service_before_sending_inventory_requests(self):
        manager = MagicMock()
        manager.info.return_value = {"identity": "unrelated-service", "api_version": API_VERSION}
        with patch.object(json_output.ManagerClient, "from_state", return_value=manager):
            code, output, error = self.invoke(["play", "ls", "--json"])
        self.assertEqual((code, output), (1, ""))
        self.assertIn("not a Nitro Play manager", error)
        manager.competitions.assert_not_called()

    def test_json_doctor_completes_unhealthy_report_with_no_state_writes(self):
        with (
            patch.object(diagnostics, "api_reachability", return_value={"reachable": True, "http_status": 200}),
            patch.object(diagnostics.shutil, "which", return_value=None),
        ):
            code, output, error = self.invoke(["doctor", "--json"])
        self.assertEqual(code, 1)
        value = json.loads(output)
        self.assertEqual((value["schema_version"], value["kind"], value["cached"]), (1, "doctor", False))
        self.assertEqual(value["data"]["credentials_file"], "missing")
        self.assertEqual(value["data"]["exit_status"], 1)
        self.assertIn("naij login", error)
        self.assertEqual(list(Path(self.root.name).iterdir()), [])

    def test_task_json_preserves_backend_id_and_number(self):
        auth = ({'username':'tester'}, ('cf','cookie'), 'bearer')
        with patch.object(cli, 'require_auth', return_value=auth), patch.object(contests, 'load_tasks', return_value=[{'id':'backend','title':'Task'}]), patch.object(contests, 'load_task_view', return_value={'task':{'id':'backend','statement':'body'}}):
            code, output, error = self.invoke(['task','org/contest','1','--json'])
        self.assertEqual(code, 0, error)
        value = json.loads(output)
        self.assertEqual(value['schema_version'], 1)
        self.assertEqual(value['data']['id'], 'backend')
        self.assertEqual(value['data']['number'], 1)

    def test_public_commands_use_configured_judge_contract(self):
        expired = "e30." + base64.urlsafe_b64encode(b'{"exp":1}').decode().rstrip("=") + ".fixture"
        sid = "12345678-9abc-4def-8123-456789abcdef"
        competition = "/api/organization/org/competition/contest"
        task_route = f"{competition}/task/73"
        submissions_route = f"{task_route}/submissions"
        detail = f"/api/submission/{sid}"
        requests = []
        raw_statement = "A task\n\nzăpadă \n"
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("data/example.txt", raw_statement)
        fixture_zip = stream.getvalue()
        task = {"id": 73, "title": "Fixtures", "statement": raw_statement,
                "hasPreJudgingScript": False, "publishTestDataDuringCompetition": True,
                "finalSubmissionLimit": 2}
        cloud_task = {"id": 77, "title": "Cloud only", "hasPreJudgingScript": True}
        task_list = [task, {"id": 74, "title": "Restricted"}, {"id": 75, "title": "Missing"},
                     {"id": 76, "title": "Invalid"}, cloud_task]

        class JudgeFixture(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def respond(self):
                parts = urlsplit(self.path)
                query = parse_qs(parts.query)
                authorization = self.headers.get("Authorization")
                incoming = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                path = parts.path
                requests.append((self.command, path, query, authorization, incoming))
                headers = {}
                status = 200
                binary = False
                if path == "/api/auth/login":
                    response = {"accessToken": expired, "refreshToken": "first-refresh"}
                    headers["x-username"] = "tester"
                elif path == "/api/auth/refreshToken":
                    response = {"access_token": "rotated-access", "refresh_token": "rotated-refresh"}
                elif path == "/api" and self.command == "HEAD":
                    response = {}
                elif authorization != "Bearer rotated-access":
                    status, response = 401, {"message": "A rotated token is required"}
                elif path == "/api/auth/antiCheat":
                    response = {"detail": "body-not-for-diagnostics"}
                elif path == f"{competition}/tasks":
                    response = task_list
                elif path == task_route:
                    response = task
                elif path == f"{task_route}/contestantFiles":
                    response = ["Custom-Data", "sample_output", "ground_truth", "pre_judging_script"]
                elif path in {f"{task_route}/file", "/api/task/73/file-content"}:
                    category = query.get("file_category", [""])[0]
                    if category == "Custom-Data":
                        binary, response = True, fixture_zip
                        headers["Content-Disposition"] = 'attachment; filename="bundle.zip"'
                    else:
                        status, response = 403, {"message": "File not available"}
                elif path == f"{competition}/task/74":
                    status, response = 403, {"message": "Task is not accessible"}
                elif path == f"{competition}/task/76":
                    response = ["not a task detail object"]
                elif path == f"{competition}/task/77":
                    response = cloud_task
                elif path == submissions_route or path == detail:
                    mode = query.get("scoring_mode", [""])[0]
                    author = query.get("author", ["tester"])[0]
                    item = {"id": sid if author == "tester" else "other-record",
                            "username": author, "state": "success", "partialTaskScore": 71}
                    if mode == "complete":
                        item["completeTaskScore"] = 93
                    if mode not in {"partial", "complete"}:
                        status, response = 400, {"message": "A scoring mode is required"}
                    elif path == submissions_route:
                        headers["X-Pagination-PageCount"] = "1" if author == "tester" else "2"
                        response = [item]
                    else:
                        response = item
                elif path == f"{task_route}/submit":
                    status, response = 201, {"submissionID": sid, "submissionConsumptionIndex": 9}
                elif path in {f"{detail}/setFinal", f"{detail}/unsetFinal"}:
                    response = {}
                else:
                    status, response = 404, {"message": "Unsupported fixture route"}
                payload = response if binary else json.dumps(response).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/zip" if binary else "application/json")
                self.send_header("Content-Length", str(len(payload)))
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(payload)

            do_HEAD = do_GET = do_POST = respond

        with ThreadingHTTPServer(("127.0.0.1", 0), JudgeFixture) as server:
            worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
            worker.start()
            base = f"http://127.0.0.1:{server.server_port}/api"
            cli_args = ["--api-url", base]
            try:
                public_error = AssertionError("configured API must not fall back to the public site")
                with (
                    patch.object(contests, "request_text", side_effect=public_error),
                    patch.object(submissions, "request_text", side_effect=public_error),
                    patch("sys.stdin", io.StringIO("fixture-password\n")),
                ):
                    def run(*words, as_json=False):
                        code, output, error = self.invoke([*cli_args, *words], validate_json=as_json)
                        self.assertEqual(code, 0, error or output)
                        return json.loads(output)["data"] if as_json else output

                    self.assertIn("user=tester", run("login", "--username", "alias", "--password-stdin"))
                    run("use", "org/contest", "1")
                    view = run("task", "--json", as_json=True)
                    self.assertEqual((view["number"], view["id"]), (1, 73))
                    self.assertEqual(view["statement"], raw_statement)
                    categories = run("download-data", "--list")
                    self.assertIn("Custom-Data\t", categories)
                    self.assertNotIn("ground_truth", categories)
                    self.assertNotIn("pre_judging_script", categories)

                    def raw_download(category, *global_args):
                        return self.invoke_raw([*cli_args, *global_args, "download-data", "-c", category, "-o", "-"])

                    self.assertEqual(raw_download("statement"), (0, raw_statement.encode("utf-8"), ""))
                    self.assertEqual(raw_download("Custom-Data"), (0, fixture_zip, ""))
                    self.assertEqual(raw_download("Custom-Data", "--submission-proxy"), (0, fixture_zip, ""))
                    code, output, error = raw_download("sample_output")
                    self.assertEqual((code, output), (1, b""))
                    self.assertIn("File not available", error)
                    for number, message in (("2", "Task is not accessible"), ("3", "HTTP 404"), ("4", None)):
                        code, output, error = self.invoke([*cli_args, "task", "org/contest", number, "--json"])
                        self.assertEqual((code, output), (1, ""))
                        if message is not None:
                            self.assertIn(message, error)
                    answer = Path(self.root.name) / "answer.csv"
                    answer.write_bytes(b"fixture,answer\n")
                    printed = run("submit", "-o", str(answer))
                    self.assertIn(f"Submission ID: {sid}", printed)
                    self.assertIn("Submission Count: 9", printed)
                    code, output, error = self.invoke(
                        [*cli_args, "submit", "-o", str(answer), "org/contest", "5"], validate_json=False
                    )
                    self.assertEqual(code, 1)
                    self.assertIn("cloud", (output + error).casefold())
                    rows = run("submissions", "--mode", "both", "--page-size", "1", "--json", as_json=True)
                    self.assertEqual({(item["id"], item["mode"]) for item in rows}, {(sid, "partial"), (sid, "complete")})
                    other = run("submissions", "--author", "other", "--page", "2", "--page-size", "1",
                                "--mode", "complete", "--json", as_json=True)
                    self.assertEqual([item["id"] for item in other], ["other-record"])
                    cached = run("ls", "--offline", "--json", as_json=True)
                    self.assertEqual({(item["id"], item["mode"]) for item in cached}, {(sid, "partial"), (sid, "complete")})
                    result = run("submission", sid, "--mode", "partial", "--json", as_json=True)
                    self.assertEqual(result["mode"], "partial")
                    result = run("submission", sid, "--mode", "complete", "--wait", "--json", as_json=True)
                    self.assertEqual(result["mode"], "complete")
                    self.assertEqual((result["partialTaskScore"], result["completeTaskScore"]), (71, 93))
                    self.assertEqual(result["state"], "success")
                    run("set-final", sid)
                    run("unset-final", sid)

                    def state_snapshot():
                        return {
                            path.name: (path.read_bytes(), path.stat().st_mode, path.stat().st_mtime_ns)
                            for path in Path(self.root.name).iterdir() if path.is_file()
                        }

                    before = state_snapshot()
                    with patch.object(diagnostics.shutil, "which", return_value=None):
                        report = run("doctor", "--json", as_json=True)
                    self.assertEqual(report["api_reachability"]["authenticated"], "accepted")
                    self.assertNotIn("body-not-for-diagnostics", json.dumps(report))
                    self.assertEqual(state_snapshot(), before)
            finally:
                server.shutdown()
                worker.join(timeout=3)

        auth = [entry for entry in requests if entry[1].startswith("/api/auth/")]
        self.assertEqual([(entry[0], entry[1]) for entry in auth], [
            ("POST", "/api/auth/login"), ("POST", "/api/auth/refreshToken"), ("GET", "/api/auth/antiCheat"),
        ])
        self.assertEqual(auth[-1][3], "Bearer rotated-access")
        reachability, = [entry for entry in requests if entry[0] == "HEAD"]
        self.assertEqual((reachability[1], reachability[3]), ("/api", None))
        encoded = base64.b64encode(hashlib.sha256(b"fixture-password").digest()).decode()
        self.assertEqual(parse_qs(auth[0][-1].decode()), {"username": ["alias"], "password": [encoded]})
        self.assertEqual(parse_qs(auth[1][-1].decode()), {"refreshToken": ["first-refresh"]})
        list_requests = [entry[2] for entry in requests if entry[1] == submissions_route]
        self.assertCountEqual(
            list_requests,
            [
                {"author": ["tester"], "page": ["1"], "page_size": ["1"], "scoring_mode": ["partial"]},
                {"author": ["tester"], "page": ["1"], "page_size": ["1"], "scoring_mode": ["complete"]},
                {"author": ["other"], "page": ["2"], "page_size": ["1"], "scoring_mode": ["complete"]},
            ],
        )
        self.assertEqual([entry[2] for entry in requests if entry[1] == detail],
                         [{"scoring_mode": ["partial"]}, {"scoring_mode": ["complete"]}])
        self.assertEqual([entry[1] for entry in requests if entry[1] in {f"{detail}/setFinal", f"{detail}/unsetFinal"}],
                         [f"{detail}/setFinal", f"{detail}/unsetFinal"])
        downloads = [(entry[1], entry[2]["file_category"]) for entry in requests
                     if entry[1] in {f"{task_route}/file", "/api/task/73/file-content"}]
        self.assertEqual(downloads, [
            (f"{task_route}/file", ["Custom-Data"]),
            ("/api/task/73/file-content", ["Custom-Data"]),
            (f"{task_route}/file", ["sample_output"]),
        ])
        self.assertNotIn(f"{competition}/task/77/submit", [entry[1] for entry in requests])
        upload, = [entry[-1] for entry in requests if entry[1] == f"{task_route}/submit"]
        self.assertIn(b'name="output"; filename="answer.csv"', upload)
        self.assertIn(b"fixture,answer\n", upload)
        self.assertNotIn(b'name="sourceCode"', upload)

    def test_raw_download_without_saved_task_keeps_stdout_empty(self):
        with patch.object(cli, "require_auth", return_value=({"username": "tester"}, ("", ""), "fixture")):
            code, out, error = self.invoke_raw(["download-data", "-c", "statement", "-o", "-"])
        self.assertEqual((code, out), (1, b""))
        self.assertIn("task", error.casefold())

    def test_auth_errors_and_progress_cannot_pollute_json(self):
        with patch.object(cli, 'require_auth', side_effect=lambda: print('login needed')):
            code, output, error = self.invoke(['contests','--json'])
        self.assertEqual(code, 1)
        self.assertEqual(output, '')
        self.assertIn('login needed', error)
        def load(*args, **kwargs): print('progress'); return []
        with patch.object(cli, 'require_auth', return_value=({}, ('',''), 'x')), patch.object(contests, 'load_competitions', side_effect=load):
            code, output, error = self.invoke(['contests','--json'])
        self.assertEqual(json.loads(output)['data'], [])
        self.assertIn('progress', error)

    def test_offline_and_readonly_use(self):
        state.update_cache("contests", "all", [
            {"organizationSlug": "org", "competitionSlug": "contest", "title": "cached"}
        ])
        with patch.object(cli, 'require_auth', side_effect=AssertionError('network/auth')):
            code, output, error = self.invoke(['ls','--offline','--json'])
        self.assertEqual(code, 0, error)
        self.assertTrue(json.loads(output)['cached'])
        self.assertEqual(json.loads(output)['data'][0]['title'], 'cached')
        code, output, error = self.invoke(['use','org/contest','--json'])
        self.assertEqual(code, 1)
        self.assertEqual(output, '')

    def test_readonly_context_hides_other_accounts_submission(self):
        item = {"id": "owned-submission", "username": "tester", "_mode": "complete"}
        state.set_contest({"organizationSlug": "org", "competitionSlug": "contest"})
        state.set_task({"id": "73"})
        state.update_cache("tasks", "org/contest", [{"id": 73}])
        state.update_cache("submissions", "org/contest/73", [item])
        state.set_submission(item)
        with patch.object(cli, "require_auth", side_effect=AssertionError("use must be local")):
            state.save_state({"username": "tester", "access_token": "fixture"})
            code, output, error = self.invoke(["use", "--json"])
            self.assertEqual(code, 0, error)
            self.assertEqual(json.loads(output)["data"]["submission"]["id"], item["id"])
            state.save_state({"username": "another", "access_token": "fixture"})
            code, output, error = self.invoke(["use", "--json"])
            self.assertEqual(code, 0, error)
            self.assertIsNone(json.loads(output)["data"]["submission"])
            code, output, error = self.invoke(["use"], validate_json=False)
            self.assertEqual(code, 0, error)
            self.assertIn("Submission: (none)", output)

    def test_json_rejects_malformed_cached_competition_without_partial_output(self):
        state.update_cache("contests", "all", [
            {"organizationSlug": "org", "competitionSlug": "contest"},
            {"title": "missing identity"},
        ])
        code, output, error = self.invoke(["ls", "--offline", "--json"])
        self.assertEqual((code, output), (1, ""))
        self.assertIn("Unexpected competition", error)

    def test_discovered_categories_complete_and_external_links_rejected(self):
        context = {'contest': {'organizationSlug':'org','competitionSlug':'contest'}, 'task':{'id':'id'},
                   'cache':{'task_files':{'org/contest/id':[{'key':'weights_v2'}]}}}
        self.assertIn('weights_v2', completion.candidates(['download-data','-c','w'], context))
        self.assertIsNone(contests.task_file_category_from_href('org','contest','id','https://unrelated.test/competitions/org/contest/id/weights_v2/download'))


class OpenAPITests(unittest.IsolatedAsyncioTestCase):
    def test_every_versioned_route_is_documented_with_security_and_responses(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        store = ManagerStore(str(Path(root.name, 'manager.db')))
        self.addCleanup(store.close)
        app = create_app(store=store, api_token='test-fixture', backend=object())
        spec = contract()
        checked_in = json.loads((Path(__file__).parents[1]/'docs/play-manager.openapi.json').read_text())
        self.assertEqual(spec, checked_in)
        actual = set()
        for route in app.router.routes():
            path = route.resource.canonical
            if path.startswith(BASE_PATH+'/api/v1/') and route.method != 'HEAD':
                actual.add((path[len(BASE_PATH):], route.method.lower()))
        expected = {(path, method) for path, value in spec['paths'].items() for method in value}
        self.assertEqual(actual, expected)
        for path, methods in spec['paths'].items():
            for method, operation in methods.items():
                self.assertTrue(operation['responses'])
                self.assertIn('security', operation)
                params = {p['name'] for p in operation['parameters'] if p['in']=='path'}
                import re
                self.assertEqual(params, set(re.findall(r'\{(\w+)\}', path)))

    def test_contract_validates(self):
        try: from openapi_spec_validator import validate
        except ImportError: self.skipTest('install openapi-spec-validator for schema validation')
        validate(contract())

    async def test_real_handler_payloads_and_streams_match_contract(self):
        from aiohttp.test_utils import TestClient, TestServer

        try:
            from jsonschema import Draft202012Validator
        except ImportError:
            self.skipTest("install jsonschema for runtime payload fixtures")

        with tempfile.TemporaryDirectory() as root:
            backend = FakeBackend()
            backend.block = asyncio.Event()
            store = ManagerStore(str(Path(root, "manager.db")))
            # This completed record makes both the first and exact final page nonempty.
            store.create_operation("older", "org/contest", "pull", {"pull": "missing"})
            store.event("older", "pulling", "Pulling fixture")
            store.finish("older", {"reference": "org/contest"})
            app = create_app(store=store, api_token="test-fixture", backend=backend, public_url="http://localhost:51123")
            async with TestClient(TestServer(app)) as client:
                spec = contract()
                host = {"Host": "localhost:51123"}
                auth = {**host, "Authorization": "Bearer test-fixture"}

                def validate(schema, payload):
                    Draft202012Validator({**schema, "components": spec["components"]}).validate(payload)

                async def request(method, path, *, route=None, status=200, headers=auth, **kwargs):
                    async with client.request(method, BASE_PATH + path, headers=headers, **kwargs) as response:
                        self.assertEqual(response.status, status, await response.text())
                        payload = await response.json()
                    description = spec["paths"][route or path.split("?", 1)[0]][method.lower()]["responses"]
                    validate(description[str(status)]["content"]["application/json"]["schema"], payload)
                    return payload

                self.assertEqual((await request("GET", "/api/v1/info", headers=host))["identity"], MANAGER_IDENTITY)
                self.assertEqual((await request("GET", "/api/v1/health", headers=host))["status"], "healthy")
                with patch.object(store, "competitions", side_effect=RuntimeError("test storage unavailable")):
                    unhealthy = await request("GET", "/api/v1/health", headers=host, status=503)
                self.assertEqual(unhealthy["status"], "unhealthy")
                self.assertEqual(await request("GET", "/api/v1/openapi.json", headers=host), spec)
                await request("GET", "/api/v1/operations", status=401, headers=host)
                await request("GET", "/api/v1/operations?limit=201", status=400)

                detail_url = "/api/v1/competitions/org/contest"
                detail_route = "/api/v1/competitions/{org}/{competition}"
                competition = await request("GET", detail_url, route=detail_route)
                self.assertEqual(competition["containers"], 2)
                action_url = f"{detail_url}/actions/pull"
                action_route = f"{detail_route}/actions/{{action}}"
                async with client.get(BASE_PATH + "/", headers=host) as dashboard:
                    session = dashboard.cookies["naij_manager_session"].value
                browser = {
                    **host, "Cookie": f"naij_manager_session={session}", "Origin": "http://localhost:51123",
                }
                await request("POST", action_url, route=action_route, headers=browser, status=403)
                browser["X-CSRF-Token"] = app["sessions"][session]["csrf"]
                rejected = {**browser, "Origin": "https://foreign.invalid"}
                await request("POST", action_url, route=action_route, headers=rejected, status=403)
                await request("POST", detail_url + "/actions/delete-workspace", route=action_route,
                              headers=browser, status=409, json={})
                self.assertEqual(backend.actions, [])
                receipt = await request("POST", action_url, route=action_route, status=202, json={"pull": "never"})
                same = await request("POST", action_url, route=action_route, status=202, json={"pull": "never"})
                operation_id = receipt["operation_id"]
                self.assertEqual(same["operation_id"], operation_id)
                task = app["operation_tasks"][operation_id]
                backend.block.set()
                await asyncio.wait_for(task, 3)

                operation = await request("GET", f"/api/v1/operations/{operation_id}", route="/api/v1/operations/{operation_id}")
                self.assertEqual(operation["status"], "complete")
                self.assertTrue(operation["events"])
                query = "/api/v1/operations?limit=1&competition=org%2Fcontest&action=pull&status=complete"
                first = await request("GET", query)
                self.assertEqual(first["operations"][0]["id"], operation_id)
                self.assertNotIn("options", first["operations"][0])
                self.assertEqual(first["next_offset"], 1)
                last = await request("GET", query + "&offset=1")
                self.assertEqual(last["operations"][0]["id"], "older")
                self.assertIsNone(last["next_offset"])

                sse = spec["paths"]["/api/v1/events"]["get"]
                self.assertEqual(sse["x-stream-format"], "sse")
                async with client.get(f"{BASE_PATH}/api/v1/events", headers=auth) as response:
                    self.assertEqual(response.content_type, "text/event-stream")
                    raw = await asyncio.wait_for(response.content.readuntil(b"\n\n"), 2)
                    fields = dict(line.split(": ", 1) for line in raw.decode().strip().splitlines())
                    event = {"event": fields["event"], "data": json.loads(fields["data"]), "retry": int(fields["retry"])}
                    validate(sse["x-stream-item-schema"], event)
                    self.assertEqual(event["event"], "sync")

                ndjson = spec["paths"][f"{detail_route}/logs/follow"]["get"]
                self.assertEqual(ndjson["x-stream-format"], "ndjson")
                async with client.get(BASE_PATH + detail_url + "/logs/follow", headers=auth) as response:
                    self.assertEqual(response.content_type, "application/x-ndjson")
                    for index, text in enumerate(("[redacted]", "safe line")):
                        raw = await asyncio.wait_for(response.content.readline(), 2)
                        line = json.loads(raw)
                        validate(ndjson["x-stream-item-schema"], line)
                        self.assertIn(text, line["line"])
                        if index == 0:
                            self.assertEqual(line["tail_count"], 2)
                        else:
                            self.assertNotIn("tail_count", line)


class HistoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_filters_pagination_timings_and_redaction(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        store = ManagerStore(str(Path(root.name, 'manager.db')))
        self.addCleanup(store.close)
        for index in range(4):
            store.create_operation(str(index), 'org/contest', 'pull', {})
            store.event(str(index), 'pulling', 'Pulling')
            store.fail(str(index), {'type':'operation_failed','message':'token=example-private-token'})
        request = MagicMock()
        request.app = {'store':store}
        request.query = {'limit':'2','offset':'1','competition':'org/contest','status':'failed','action':'pull'}
        value = json.loads((await operations(request)).text)
        self.assertEqual(len(value['operations']), 2)
        self.assertEqual(value['next_offset'], 3)
        item = value['operations'][0]
        self.assertIn('duration', item)
        self.assertIn('started_at', item)
        self.assertIn('finished_at', item)
        self.assertNotIn('example-private-token', json.dumps(value))
        self.assertNotIn('events', item)
        self.assertNotIn('options', item)
