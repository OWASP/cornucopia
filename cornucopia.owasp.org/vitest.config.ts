import { defineConfig } from 'vitest/config';
import { svelte } from '@sveltejs/vite-plugin-svelte';
import path from 'path';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
    plugins: [svelte()],
    resolve: {
        alias: {
            $lib: path.resolve(__dirname, './src/lib'),
            $domain: path.resolve(__dirname, './src/domain')
        }
    },
    test: {
        coverage: {
            enabled: true,
            provider: 'v8',
            reporter: ['text', 'json', 'lcov'],
            reportsDirectory: './coverage',
            thresholds: {
                autoUpdate: false,
                statements: 95,
                branches: 95,
                functions: 100,
                lines: 95
            },
            exclude: [
                'node_modules/',
                'dist/',
                '**/*.config.{js,ts}',
                '**/*.d.ts',
                'data/**',
                'cache/**',
                'script/**',
                'static/**',
                'src/scripts/**',
                'build/**',
                '/.svelte-kit/**',
                'src/routes/**/*.server.ts',
                'src/routes/**/*.server.js',
                'metadata.test.ts'
            ]
        },
        include: ['**/*.test.ts', '**/*.test.tsx'],
        exclude: [
            'node_modules/',
            'dist/',
            '**/*.config.{js,ts}',
            '**/*.d.ts',
            'data/**',
            'cache/**',
            'script/**',
            'static/**',
            'src/scripts/**',
            'build/**',
            '/.svelte-kit/**',
                'src/routes/**/*.server.ts',
                'src/routes/**/*.server.js',
                'metadata.test.ts'
            ]
    }
});
