import { copyFile, mkdir, readdir, rm } from 'node:fs/promises';
import { basename, join, sep } from 'node:path';

const pages = await readdir('src/content/docs', { recursive: true });
const prefix = `ro${sep}`;
const english = new Set();
const romanian = new Set();
for (const path of pages) {
  if (!/\.mdx?$/.test(path)) continue;
  if (path.startsWith(prefix)) romanian.add(path.slice(prefix.length));
  else english.add(path);
}
const differences = [
  ...english.difference(romanian).values().map(p => `Missing translation: ro/${p}`),
  ...romanian.difference(english).values().map(p => `Extra translation: ro/${p}`),
];
if (differences.length) throw new Error(differences.join('\n'));

const media = 'public/media';
const assets = [
  ...['naij.svg', 'naij-icon.svg', 'naij.png', 'social.png', 'social-ro.png',
    'replay.gif', 'replay.webm', 'colab-launcher.png', 'tui-overview.png',
    'tui-keyboard.gif', 'play-manager.png'].map(file => `docs/assets/${file}`),
  ...['inter', 'lexend-deca'].flatMap(font => ['latin', 'latin-ext'].map(
    range => `src/nitro_ai_judge_cli/manager/assets/${font}-${range}.woff2`)),
  'NOTICE', 'LICENSES/Inter-OFL-1.1.txt', 'LICENSES/Lexend-OFL-1.1.txt',
];
await rm(media, { recursive: true, force: true });
await mkdir(media, { recursive: true });
await Promise.all(assets.map(file => copyFile(`../${file}`, join(media, basename(file)))));
