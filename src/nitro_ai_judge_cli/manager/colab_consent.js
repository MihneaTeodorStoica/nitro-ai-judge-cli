// Lab's ServerConnection sends a Request and may append a cache-busting query.
// Keep the extension's login POST and response intact; only add its consent UI.
(() => {
  const { baseUrl } = JSON.parse(document.getElementById('jupyter-config-data').textContent);
  const api = new URL('api/jupyterlab-colab/', new URL(baseUrl, location.origin));
  const login = api.href + 'login';
  const send = window.fetch.bind(window);

  window.fetch = function (request, init) {
    if (!(request instanceof Request) || request.method !== 'POST' ||
        !(request.url === login || request.url.startsWith(login + '?'))) {
      return send(request, init);
    }

    request.headers.set('X-Naij-Colab-Login', crypto.randomUUID());
    const result = send(request, init);
    const controller = new AbortController();
    const { signal } = controller;
    const post = action => send(api.href + 'oauth/' + action, {
      method: 'POST', headers: request.headers, credentials: 'same-origin',
      cache: 'no-store', redirect: 'error', signal
    });
    let dialog;

    async function cancel() {
      if (signal.aborted) {
        return;
      }
      try {
        if ((await post('cancel')).ok) {
          return;
        }
      } catch {
        // The extension's login POST may have finished and aborted this request.
      }
      if (!signal.aborted) {
        window.alert('JupyterLab could not cancel Google sign-in. It will expire in five minutes.');
      }
    }

    async function present() {
      let response;
      do {
        response = await post('consent');
      } while (response.status === 204 && !signal.aborted);
      if (!response.ok) {
        return cancel();
      }
      const { url } = await response.json();
      if (signal.aborted) {
        return;
      }
      if (new URL(url).origin !== 'https://accounts.google.com') {
        return cancel();
      }
      dialog = document.createElement('dialog');
      dialog.style.cssText = 'background:var(--jp-layout-color1);color:var(--jp-ui-font-color1);' +
        'font:var(--jp-ui-font-size1) var(--jp-ui-font-family);border:1px solid var(--jp-border-color1);' +
        'box-shadow:var(--jp-elevation-z8);padding:24px;max-width:28em';
      dialog.innerHTML = `
        <form method="dialog">
          <h2>Sign in to Google Colab</h2>
          <p>Keep JupyterLab open while you choose a Google account in a new tab.</p>
          <a target="_blank" rel="noopener noreferrer" style="color:var(--jp-brand-color1)">Continue to Google</a>
          <button type="submit" style="float:right">Cancel</button>
        </form>`;
      dialog.querySelector('a').href = url;
      dialog.addEventListener('close', cancel, { once: true });
      document.body.append(dialog);
      dialog.showModal();
    }

    present().catch(cancel);
    return result.finally(() => {
      controller.abort();
      dialog?.remove();
    });
  };
})();
