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
