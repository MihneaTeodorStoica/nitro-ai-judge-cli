import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode

from nitro_ai_judge_cli import play_colab as colab
from nitro_ai_judge_cli.manager.backend import DockerBackend, FALLBACK_IMAGES


class ColabTests(unittest.IsolatedAsyncioTestCase):
    def test_only_google_desktop_loopback_callbacks_are_forwarded(self):
        def consent(redirect, **changes):
            args = dict(redirect_uri=redirect, state='random', response_type='code', code_challenge_method='S256')
            args.update(changes)
            return 'https://accounts.google.com/o/oauth2/auth?' + urlencode(args)

        local = 'http://127.0.0.1:49153/'
        self.assertEqual(colab._callback_port(consent(local)), 49153)
        for url in (
            consent('http://127.0.0.1:65536/'), consent('http://127.0.0.1:80/'),
            consent('http://127.0.0.1:49153/other'), consent('http://localhost:49153/'),
            consent('http://192.168.1.1:49153/'), consent(local, response_type='token'),
            consent(local).replace('accounts.google.com', 'accounts.google.com.example.org'),
            consent(local) + '&redirect_uri=other', consent(local) + '\nfile:///tmp/test',
        ):
            with self.subTest(url=url):
                self.assertIsNone(colab._callback_port(url))

    def test_running_missing_or_busy_workspace_never_starts_colab(self):
        for snapshot in (
            {}, {'workspace': 'vol', 'workspace_state': 'running'},
            {'workspace': 'vol', 'workspace_state': 'ready', 'operation': {'status': 'queued'}},
            {'workspace': 'vol', 'workspace_state': 'stopped', 'operation': {'status': 'running'}},
            {'workspace': '/host', 'workspace_state': 'stopped'},
        ):
            with self.subTest(snapshot=snapshot), self.assertRaisesRegex(RuntimeError, 'workspace|stop'):
                colab.open_colab('org', 'contest', snapshot, yes=True)

    def test_completed_stop_does_not_authorize_another_contests_volume(self):
        snapshot = {'workspace': 'other', 'workspace_state': 'stopped', 'operation': {'status': 'complete'}}
        labels = DockerBackend.labels('org', 'other', 'workspace', workspace='other')
        with (
            patch.object(colab, 'load_manager_config', return_value={}),
            patch.object(colab, 'resolve_docker_endpoint'),
            patch.object(colab, 'run_process') as command,
        ):
            command.return_value.returncode = 0
            command.return_value.stdout = json.dumps([{'Labels': labels}])
            with self.assertRaisesRegex(RuntimeError, 'unverified'):
                colab.open_colab('org', 'contest', snapshot, yes=True)

    async def test_saved_fallback_loses_broken_kernel_and_plugin_once(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = DockerBackend(directory, 'manager:test')
            compose = backend._compose('org', 'contest', images=FALLBACK_IMAGES, gpu=None, pull_policy='never')
            notebook = compose['services']['jupyter-server']
            masks = notebook['volumes'][-2:]
            del notebook['volumes'][-2:]
            path = Path(backend.compose_path('org', 'contest'))
            backend._atomic_compose(str(path), compose)
            backend._write_volume_file = AsyncMock()
            backend._gpu_mode = AsyncMock(return_value=None)
            self.assertEqual(await backend._refresh_notebook('org', 'contest'), compose)
            updated = json.loads(path.read_text())['services']['jupyter-server']
            self.assertEqual(updated['volumes'], notebook['volumes'] + masks)
            self.assertEqual({m['target'] for m in masks}, {
                '/opt/conda/share/jupyter/kernels/google-colab',
                '/opt/conda/share/jupyter/labextensions/jupyterlab-colab',
            })
            self.assertTrue(all(m['read_only'] and m['volume']['nocopy'] for m in masks))
            self.assertIsNone(await backend._refresh_notebook('org', 'contest'))
            official = backend._compose('org', 'contest', gpu=None, pull_policy='never')
            self.assertEqual(official['services']['jupyter-server']['volumes'], notebook['volumes'])
