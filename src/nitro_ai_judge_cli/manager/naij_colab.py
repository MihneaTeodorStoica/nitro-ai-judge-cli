"""Jupyter Server adapter loaded only by the pinned local Play fallback."""

import hashlib
import hmac
import os
from pathlib import Path
import re
import stat
from urllib.parse import urlsplit

from jupyter_server.utils import url_path_join
from jupyterlab_colab import server
from jupyterlab_colab.grants import PRIVATE_DIR, Private
from jupyterlab_colab.runtime import RuntimeManager
from jupyterlab_colab.terminal import TerminalSocket
from oauth_authenticator import OAuthIdentityProvider
from tornado import web

import colab_consent
import colab_network


class Workspace(Private):
    def prepare_state(self):
        # Linux inherits the image's setgid even on mkdir(0700). Normalize
        # only that bit on our own private directory before recovery starts.
        if self.root.stat().st_mode & stat.S_ISGID:
            directory = self.root / PRIVATE_DIR
            directory.mkdir(mode=0o700, exist_ok=True)
            fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                info = os.fstat(fd)
                if info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o2700:
                    os.fchmod(fd, 0o700)
            finally:
                os.close(fd)

    def folders(self, cwd):
        # In Play the mount itself is the project, not the desktop user's home.
        # Never grant a parent, unmounted home, hidden folder or symlink. The
        # upstream mirror excludes dotfiles (including the nested account mount).
        # colab_start.sh verifies both Linux bind mounts before dropping root.
        if cwd == self.root == Path('/home/jovyan'):
            return [str(cwd)]
        return super().folders(cwd)


class PlayAccess(server._Access):
    def __init__(self, manager, origin, proof_hash):
        super().__init__(manager)
        self.origin = origin
        self.proof_hash = proof_hash

    def require_owner(self, handler, *, socket=False):
        request = handler.request
        origin = request.headers.get('Origin')
        proof = request.headers.get('X-Naij-Notebook-Proof', '')
        user = handler.current_user
        # Container peers aren't loopback. Authenticate the per-workspace hop
        # independently of forwarded addresses, then require Nitro's active user.
        if (not hmac.compare_digest(hashlib.sha256(proof.encode()).hexdigest(), self.proof_hash)
                or f'{request.protocol}://{request.host}'.lower() != self.origin
                or ((socket or origin is not None) and origin != self.origin)
                or not user or not user.username or self.owner not in (None, user.username)
                or not handler.settings['identity_provider']._holds_tokens_for_user(user)):
            raise web.HTTPError(403)
        self.owner = user.username


class PlayColab(server.ColabExtensionApp):
    name = 'naij_colab'

    def initialize_handlers(self):
        app = self.serverapp
        webapp = app.web_app
        origin = os.environ['NAIJ_COLAB_ORIGIN']
        if (urlsplit(origin).hostname not in {'localhost', '127.0.0.1', '::1'}
                or type(webapp.settings['identity_provider']) is not OAuthIdentityProvider
                or webapp.settings['disable_check_xsrf']):
            raise RuntimeError('Colab requires authenticated, local Nitro Play')
        webapp.settings['allow_origin'] = origin
        base = re.escape(webapp.settings['base_url'])
        server._protect_contents(app, base)
        workspace = Workspace(Path(app.root_dir).resolve(strict=True))
        workspace.prepare_state()
        manager = RuntimeManager(app)
        manager.grants = workspace
        access = PlayAccess(manager, origin, os.environ['NAIJ_COLAB_PROXY_SHA256'])
        prefix = url_path_join(base, 'api/jupyterlab-colab')
        webapp.add_handlers('.*$', [
            (url_path_join(prefix, server._ROUTES), server._API, {'access': access}),
            (url_path_join(prefix, 'events'), server._Events, {'access': access}),
            (url_path_join(prefix, rf'terminals/({server._ID})/ws'), TerminalSocket, {'access': access}),
        ])
        colab_network.install(app)
        colab_consent.install(app, access, origin)
        app.kernel_manager.colab_access = access
        app.kernel_manager.colab_manager = manager


def _jupyter_server_extension_points():
    return [{'module': __name__, 'app': PlayColab}]
