import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock

from nitro_ai_judge_cli.manager.backend import DockerBackend, FALLBACK_IMAGES, COLAB_ACCOUNT_VOLUME


class ColabTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.local = DockerBackend(directory.name, 'manager:test', local_origin='http://localhost:51123', api_token='manager-secret')
        self.lan = DockerBackend(directory.name, 'manager:test')

    def compose(self, manager, images=FALLBACK_IMAGES):
        return manager._compose('org', 'contest', images=images, gpu=None, pull_policy='never')

    def test_gateway_only_in_local_fallback_and_never_in_proxy(self):
        for manager, images, enabled in ((self.local, FALLBACK_IMAGES, True), (self.local, None, False),
                                         (self.lan, FALLBACK_IMAGES, False)):
            with self.subTest(local=manager is self.local, images=images):
                compose = self.compose(manager, images)
                self.assertEqual(set(compose['services']), {'jupyter-server', 'submission-proxy'})
                notebook = compose['services']['jupyter-server']
                self.assertNotIn('manager-secret', json.dumps(compose))
                self.assertNotIn('NAIJ_COLAB_GATEWAY_KEY', json.dumps(compose['services']['submission-proxy']))
                self.assertIn(COLAB_ACCOUNT_VOLUME, json.dumps(notebook['volumes']))
                self.assertEqual('NAIJ_COLAB_GATEWAY_KEY' in notebook['environment'], enabled)
                self.assertEqual('entrypoint' in notebook, enabled)
                self.assertEqual('NAIJ_COLAB_ORIGIN' in notebook['environment'], enabled)
                if enabled:
                    digest = notebook['environment']['NAIJ_COLAB_PROXY_SHA256']
                    for contest in ('contest', 'another'):
                        proof = manager.notebook_proof(f'/nitro/competitions/org/{contest}/jupyter/')
                        self.assertEqual(digest == hashlib.sha256(proof.encode()).hexdigest(), contest == 'contest')

    async def test_saved_masked_launcher_upgrades_once_and_lan_revokes_egress(self):
        old = self.compose(self.lan)
        path = self.local.compose_path('org', 'contest')
        self.local._atomic_compose(path, old)
        for manager in (self.local, self.lan):
            manager._gpu_mode = AsyncMock(return_value=None)
            manager._write_notebook_config = AsyncMock()
        self.assertEqual(await self.local._refresh_notebook('org', 'contest'), old)
        updated = json.loads(Path(path).read_text())
        self.assertEqual(updated, self.compose(self.local))
        self.assertNotIn('/opt/conda/share/jupyter/', json.dumps(updated))
        self.assertIsNone(await self.local._refresh_notebook('org', 'contest'))
        self.local._write_notebook_config.assert_awaited_once()
        self.assertEqual(await self.lan._refresh_notebook('org', 'contest'), updated)
        self.assertEqual(json.loads(Path(path).read_text()), old)
