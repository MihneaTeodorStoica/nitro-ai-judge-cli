"""Local, single-user Colab sessions for stopped Play workspaces."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import secrets
import socketserver
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .manager.backend import (
    COLAB_ACCOUNT_LABELS, COLAB_ACCOUNT_PATH, COLAB_ACCOUNT_VOLUME, FALLBACK_IMAGES,
    DockerBackend,
)
from .manager.gpu import detect_gpu, gpu_run_args
from .play_manager_client import ACTIVE_OPERATION_STATUSES
from .play_manager_lifecycle import load_manager_config, resolve_docker_endpoint, run_process

# A TCP stream per engine exec keeps both endpoints on loopback. No host
# networking, published container ports, forwarded headers or cookie rewriting.
_FORWARD = """
import os, select, socket, sys
with socket.create_connection(('127.0.0.1', int(sys.argv[1]))) as sock:
    sock.settimeout(None)
    while True:
        ready, _, _ = select.select([0, sock], [], [])
        if sock in ready:
            data = sock.recv(65536)
            if not data:
                break
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        if 0 in ready:
            data = os.read(0, 65536)
            if not data:
                break
            sock.sendall(data)
"""


@contextlib.contextmanager
def _tunnel(runtime: str, container: str, port: int, *, local_port: int = 0):
    class Forward(socketserver.BaseRequestHandler):
        def handle(self):
            subprocess.run(
                [runtime, 'exec', '-i', container, '/opt/conda/bin/python', '-I',
                 '-c', _FORWARD, str(port)],
                stdin=self.request, stdout=self.request, stderr=subprocess.DEVNULL,
                check=False,
            )

    with socketserver.ThreadingTCPServer(('127.0.0.1', local_port), Forward) as listener:
        listener.daemon_threads = True
        thread = threading.Thread(target=listener.serve_forever, daemon=True)
        thread.start()
        try:
            yield listener.server_address[1]
        finally:
            listener.shutdown()
            thread.join()


def _callback_port(url: str) -> int | None:
    # Never treat arbitrary container output as a request to open a host URL.
    if not url.startswith('https://accounts.google.com/o/oauth2/auth?'):
        return None
    if not url.isascii() or any(ord(char) <= 32 or ord(char) == 127 for char in url):
        return None
    query = parse_qs(urlsplit(url).query, keep_blank_values=True)
    redirect = query.get('redirect_uri', [])
    if (len(redirect) != 1 or query.get('response_type') != ['code']
            or query.get('code_challenge_method') != ['S256'] or not query.get('state')):
        return None
    match = re.fullmatch(r'http://127\.0\.0\.1:(\d{4,5})/', redirect[0])
    if match and 1024 <= (port := int(match[1])) <= 65535:
        return port
    return None


def _check_volume(runtime: str, name: str, expected: dict[str, str]) -> None:
    result = run_process([runtime, 'volume', 'inspect', name], check=False)
    if result.returncode:
        raise RuntimeError(f'Missing Play volume {name}. Run `naij play` and stop it first.')
    labels = json.loads(result.stdout)[0].get('Labels') or {}
    if any(labels.get(key) != value for key, value in expected.items()):
        raise RuntimeError(f'Refusing to mount unverified Play volume {name}')


def _session(runtime: str, container: str) -> None:
    token = secrets.token_urlsafe(32)
    with subprocess.Popen(
        [runtime, 'start', '-ai', container], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        start_new_session=True,
    ) as process:
        try:
            process.stdin.write((token + '\n').encode())
            process.stdin.flush()
            with _tunnel(runtime, container, 8888) as port, contextlib.ExitStack() as login:
                ready = False
                for line in process.stdout:
                    if line == b'ready\n' and not ready:
                        ready = True
                        print('Colab is open locally. Release runtimes before stopping with Ctrl+C.', flush=True)
                        if not webbrowser.open(f'http://127.0.0.1:{port}/lab?token={token}'):
                            raise RuntimeError('No desktop browser available for local Colab.')
                        continue
                    url = line.rstrip(b'\r\n').decode('utf-8', errors='replace')
                    callback = _callback_port(url)
                    if ready and callback:
                        login.close()
                        try:
                            login.enter_context(_tunnel(runtime, container, callback, local_port=callback))
                        except OSError:
                            print('Google callback port unavailable. Retry Sign In.', file=sys.stderr)
                            continue
                        if not webbrowser.open(url):
                            raise RuntimeError('Could not open the Google consent page.')
                if process.wait() or not ready:
                    raise RuntimeError('The local Colab container exited unexpectedly.')
        finally:
            if process.poll() is None:
                run_process([runtime, 'stop', '-t', '15', container], check=False, timeout=30)


def open_colab(
    org: str, competition: str, snapshot: dict, *, yes: bool, gpu: bool | None = None,
) -> int:
    reference = f'{org}/{competition}'
    workspace = snapshot.get('workspace')
    if not workspace:
        raise RuntimeError(f'No workspace. Run `naij play {reference}` first.')
    operation = snapshot.get('operation') or {}
    if (snapshot.get('workspace_state') not in ('stopped', 'ready')
            or operation.get('status') in ACTIVE_OPERATION_STATUSES):
        raise RuntimeError(f'Wait for operations to finish and run `naij play stop {reference}` first.')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', workspace):
        raise RuntimeError('Invalid Play workspace volume')
    config = load_manager_config() or {}
    runtime = resolve_docker_endpoint(config.get('container_runtime')).runtime
    _check_volume(runtime, workspace, DockerBackend.labels(org, competition, 'workspace', workspace=workspace))
    _check_volume(runtime, COLAB_ACCOUNT_VOLUME, COLAB_ACCOUNT_LABELS)
    print(f'Colab gets network access and read/write access to {reference} and the shared Google account. '
          'Files in the folder you select can be sent to Google.')
    if not yes:
        if not sys.stdin.isatty():
            raise RuntimeError('Opening Colab non-interactively requires --yes')
        if input('Open this trusted workspace in Colab? [y/N] ').strip().lower() != 'y':
            return 1
    image = FALLBACK_IMAGES[0]
    if run_process([runtime, 'image', 'inspect', image], check=False).returncode:
        run_process([runtime, 'pull', image], timeout=None)
    mode = asyncio.run(detect_gpu(
        DockerBackend.run, image, gpu, runtime=runtime, manager_image=config['image'],
        allow_unlabeled=not config.get('gpu_require_labels'),
    ))
    print(f'Local notebook: NVIDIA GPU ({mode})' if mode else 'Local notebook: CPU')
    bootstrap = Path(__file__).with_name('_colab_server.py').read_text(encoding='utf-8')
    tmpfs_options = 'ro,notmpcopyup' if runtime == 'podman' else 'ro'
    container = run_process([
        runtime, 'create', '--rm', '-i', '--pull=never', '--log-driver=none',
        *gpu_run_args(mode),
        '--name', f'{DockerBackend.names(org, competition)["project"]}-colab',
        '--user', '1000:100', '--cap-drop=ALL', '--security-opt=no-new-privileges',
        '-v', f'{workspace}:/workspace:nocopy',
        '-v', f'{COLAB_ACCOUNT_VOLUME}:{COLAB_ACCOUNT_PATH}:nocopy',
        '--tmpfs', f'/opt/conda/share/jupyter/labextensions/submit-judge-extension:{tmpfs_options}',
        '--entrypoint', '/opt/conda/bin/python', image, '-I', '-c', bootstrap,
    ], timeout=None).stdout.strip()
    try:
        _session(runtime, container)
    except OSError as exc:
        raise RuntimeError(f'Cannot run the local Colab session: {exc}') from exc
    finally:
        run_process([runtime, 'rm', '-f', container], check=False, timeout=30)
    return 0
