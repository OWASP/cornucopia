import adapter from '@sveltejs/adapter-static';
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte';
import { config } from 'dotenv';
import { getSvelteEntries, getAppConfig } from './script/app-config.js';
import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';
import VitePluginRestart from 'vite-plugin-restart';
import { viteStaticCopy } from 'vite-plugin-static-copy'
import path from 'path';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const vitePluginRestartOptions = {restart: ['./data/**']}

// This copies the content from the filesystem data folder to the static file location under '/data/' available at runtime.
// Also copies to server output for prerendering
const viteStaticCopyTargets = [
	{ src: './data/**/*', dest: './' },
	{ src: './data/**/*', dest: '../server/' }
];

const viteStaticCopyOptions = { targets: viteStaticCopyTargets };

config();

const { svelte: svelteConfig } = getAppConfig();
const cardEntries = svelteConfig.prerendered;

export const svelteKitConfig: Parameters<typeof sveltekit>[0] = {
	preprocess: vitePreprocess(),
	appDir: svelteConfig.appDir,
	adapter: adapter({
		fallback: '/error'
	}),
	alias: { $data: 'data', $domain: 'src/domain' },
	prerender: {
		concurrency: 1,
		handleHttpError: ({ status, path, referrer, referenceType, message }) => {
			console.error(`\n[prerender error] HTTP ${status} on ${path}\n` + `  Referrer: ${referrer ?? '(direct entry)'}\n` + `  Reference Type: ${referenceType}\n` + `  Message: ${message}\n`);

			const errorCategory = status >= 500
				? 'Prerender SSR failure'
				: status === 404 ? 'Prerender route not found' : 'Prerender HTTP error';

			const linkedFrom = referrer ? ` (linked from ${referrer})` : '';

			throw new Error(`${errorCategory} (HTTP ${status}) on ${path}${linkedFrom}: ${message}`);
		},

		handleMissingId: ({ path: _path, id, referrers: _referrers, message }) => {
			if (id == 'card') return;

			throw new Error(message);
		},
		entries: getSvelteEntries(cardEntries)
	},
	csrf: {
		trustedOrigins: [
			'https://owaspcornucopia.org',
			'https://cornucopia.owasp.org'
		]
	}
};

export default defineConfig({
	resolve: {
		alias: {
			$domain: path.resolve(__dirname, './src/domain')
		}
	},
	plugins: [
		sveltekit(svelteKitConfig),
		VitePluginRestart(vitePluginRestartOptions),
		viteStaticCopy(viteStaticCopyOptions)
	]
});
