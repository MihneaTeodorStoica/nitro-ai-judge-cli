import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';

const repository = 'https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli';

export default defineConfig({
  site: 'https://mihneateodorstoica.github.io',
  base: '/nitro-ai-judge-cli',
  trailingSlash: 'always',
  output: 'static',
  integrations: [starlight({
    title: 'Nitro AI Judge CLI',
    favicon: '/media/naij-icon.svg',
    defaultLocale: 'root',
    locales: {
      root: { label: 'English', lang: 'en' },
      ro: { label: 'Română', lang: 'ro' },
    },
    social: [{ icon: 'github', label: 'GitHub', href: repository }],
    editLink: { baseUrl: `${repository}/edit/main/site/` },
    sidebar: [
      { label: 'Start here', translations: { ro: 'Începe aici' }, items: ['install', 'replay', 'colab'] },
      { label: 'Workflows', translations: { ro: 'Moduri de lucru' }, items: ['contest', 'terminal', 'automation', 'play'] },
      { label: 'Help', translations: { ro: 'Ajutor' }, items: ['troubleshooting', 'safety', 'contribute'] },
    ],
    components: { Hero: './src/components/Replay.astro' },
    customCss: ['./src/styles/naij.css'],
  })],
});
