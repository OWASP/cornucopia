import { describe, expect, it, vi } from 'vitest';
import { render } from 'svelte/server';

vi.mock('$app/paths', () => ({ resolve: (p: string) => p }));
vi.mock('$lib/components/renderers/renderers', () => ({ renderers: {} }));
vi.mock('$lib/utils/text', () => ({ Text: { Format: (s: string) => s } }));
vi.mock('$lib/components/viewSourceOnGithub.svelte', () => ({ default: () => {} }));

import Page from './+page.svelte';
import type { PageMetadata } from '$lib/types/metadata.js';

describe('taxonomy/[...path] +page.svelte metadata', () => {
    it('renders Metadata component tags instead of hardcoded /taxonomy canonical', () => {
        const metadata: PageMetadata = {
            title: 'sql-injection | OWASP Cornucopia Taxonomy',
            description: 'sql-injection',
            keywords: 'OWASP, Cornucopia, taxonomy, threat modeling, requirements',
            canonicalUrl: 'https://cornucopia.owasp.org/taxonomy/attacks/sql-injection',
            type: 'website'
        };

        const { head } = render(Page, {
            props: {
                data: {
                    metadata,
                    categories: ['sub-category'],
                    content: 'Sample taxonomy content',
                    path: '/taxonomy/attacks/sql-injection',
                    truePath: 'data/taxonomy/en/attacks/sql-injection',
                    title: 'sql-injection'
                }
            }
        });

        expect(head).toContain('<link rel="canonical" href="https://cornucopia.owasp.org/taxonomy/attacks/sql-injection"');
        expect(head).not.toContain('href="/taxonomy"');
        expect(head).toContain('<meta property="og:url" content="https://cornucopia.owasp.org/taxonomy/attacks/sql-injection"');
        expect(head).toContain('<meta property="og:image"');
        expect(head).toContain('<meta name="twitter:image"');
        expect(head).toContain('<script type="application/ld+json">');
        expect(head).toContain('https://cornucopia.owasp.org/taxonomy/attacks/sql-injection');
    });

    it('renders custom imageUrl and default og:type when optional metadata fields vary', () => {
        const metadata: PageMetadata = {
            title: 'asvs-5.0 | OWASP Cornucopia Taxonomy',
            description: 'asvs-5.0',
            keywords: 'OWASP, Cornucopia, taxonomy',
            canonicalUrl: 'https://cornucopia.owasp.org/taxonomy/asvs-5.0',
            imageUrl: 'https://cornucopia.owasp.org/images/custom.png'
        };

        const { head } = render(Page, {
            props: {
                data: {
                    metadata,
                    categories: [],
                    content: '',
                    path: '/taxonomy/asvs-5.0',
                    truePath: 'data/taxonomy/en/asvs-5.0',
                    title: 'asvs-5.0'
                }
            }
        });

        expect(head).toContain('<meta property="og:type" content="website"');
        expect(head).toContain('<meta property="og:image" content="https://cornucopia.owasp.org/images/custom.png"');
        expect(head).toContain('<meta name="twitter:image" content="https://cornucopia.owasp.org/images/custom.png"');
    });

    it('omits Metadata tags when data.metadata is missing', () => {
        const { head } = render(Page, {
            props: {
                data: {
                    categories: [],
                    content: '',
                    path: '/taxonomy/attacks',
                    truePath: 'data/taxonomy/en/attacks',
                    title: 'attacks'
                }
            }
        });

        expect(head).not.toContain('rel="canonical"');
    });
});

describe('taxonomy/[...path] +page.server load', () => {
    it('loads taxonomy directories and strips trailing slashes from path, title, and canonicalUrl', async () => {
        const { load } = await import('./+page.server');
        const result = await load({
            url: new URL('https://cornucopia.owasp.org/taxonomy/attacks/'),
            params: { path: 'attacks/' },
        } as Parameters<typeof load>[0]);

        expect(result.path).toBe('/taxonomy/attacks');
        expect(result.title).toBe('attacks');
        expect(result.categories.length).toBeGreaterThan(0);
        expect(result.metadata.title).toBe('attacks | OWASP Cornucopia Taxonomy');
        expect(result.metadata.canonicalUrl).toBe('https://cornucopia.owasp.org/taxonomy/attacks');

        const rootResult = await load({
            url: new URL('https://cornucopia.owasp.org/taxonomy/'),
            params: { path: '/' },
        } as Parameters<typeof load>[0]);
        expect(rootResult.metadata.canonicalUrl).toBe('https://cornucopia.owasp.org/taxonomy');
    });

    it('loads taxonomy leaf markdown pages', async () => {
        const { load } = await import('./+page.server');
        const result = await load({
            url: new URL('https://cornucopia.owasp.org/taxonomy/attacks/sql-injection'),
            params: { path: 'attacks/sql-injection' },
        } as Parameters<typeof load>[0]);

        expect(result.categories).toEqual([]);
        expect(result.content.length).toBeGreaterThan(0);
        expect(result.truePath).toBe('data/taxonomy/en/Attacks/Sql-Injection');
    });

    it('throws HTTP 404 when neither taxonomy categories nor markdown content exist', async () => {
        const { load } = await import('./+page.server');
        await expect(
            load({
                url: new URL('https://cornucopia.owasp.org/taxonomy/attacks/does-not-exist'),
                params: { path: 'attacks/does-not-exist' },
            } as Parameters<typeof load>[0])
        ).rejects.toMatchObject({ status: 404 });
    });
});
