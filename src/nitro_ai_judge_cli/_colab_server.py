"""Executed with python -I inside the pinned notebook, never on the host."""


def main():
    import json
    from importlib.resources import files
    from urllib.parse import parse_qs, urlsplit
    import os
    import sys
    import tempfile
    from pathlib import Path

    from jupyter_server.serverapp import ServerApp

    # Keep the workspace out of sys.path, HOME, and Jupyter's configuration.
    # The image's normal /etc/jupyter config selects the contest OAuth provider.
    private = Path(tempfile.mkdtemp())
    config = private / 'colab_config.py'
    config.touch()
    os.environ['JUPYTER_TOKEN'] = sys.stdin.readline().strip()
    if not os.environ['JUPYTER_TOKEN']:
        raise SystemExit('Missing local Jupyter token')
    os.environ['PATH'] = str(private) + os.pathsep + os.environ['PATH']
    # The extension launches xdg-open in a subprocess with detached stdio.
    # Pass its Google consent URL to the desktop CLI, not a container log.
    fifo = private / 'browser'
    os.mkfifo(fifo, 0o600)
    browser = private / 'xdg-open'
    browser.write_text(f'#!/bin/sh\nprintf "%s\\n" "$1" > {fifo}\n')
    browser.chmod(0o700)
    fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)

    server = ServerApp.instance()
    server.initialize([
        f'--config={config}', '--no-browser', '--ServerApp.ip=127.0.0.1',
        '--ServerApp.port=8888', '--ServerApp.port_retries=0',
        '--ServerApp.root_dir=/workspace', '--ServerApp.default_url=/lab',
        '--ServerApp.allow_remote_access=False', '--ServerApp.trust_xheaders=False',
        '--ServerApp.disable_check_xsrf=False', '--ServerApp.quit_button=True',
        '--ServerApp.log_level=WARN',
    ])
    if not getattr(server.kernel_manager, 'colab_manager', None):
        raise SystemExit('The Colab server extension did not initialize')

    client = json.loads(files('colab_cli').joinpath('oauth_config.json').read_text())['installed']

    def forward_url(fd, events):
        url = os.read(fd, 4096).decode('ascii').strip()
        if (url.startswith(client['auth_uri'] + '?')
                and parse_qs(urlsplit(url).query).get('client_id') == [client['client_id']]):
            print(url, flush=True)

    server.io_loop.add_handler(fd, forward_url, server.io_loop.READ)
    server.io_loop.add_callback(lambda: print('ready', flush=True))
    server.start()


if __name__ == '__main__':
    main()
