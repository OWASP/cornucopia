import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { GET } from './+server';
import { DeckService } from '$lib/services/deckService';
import { AsvsService } from '$lib/services/asvsService';

describe('GET /api/asvs/[edition]/[version]', () => {
    beforeEach(() => {
        vi.restoreAllMocks();
    });

    afterEach(() => {
        vi.restoreAllMocks();
    });

    it('returns ASVS mapping data with component asvs for a valid edition and version', async () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(true);
        vi.spyOn(AsvsService, 'getAsvsData').mockReturnValue({
            '1.1.1': {
                capec_codes: ['120'],
                description: 'Verify security requirements.',
                level: '1'
            }
        });

        const response = await GET({ params: { edition: 'webapp', version: '3.0' } } as Parameters<typeof GET>[0]);

        expect(response.status).toBe(200);
        expect(response.headers.get('content-type')).toContain('application/json');
        expect(await response.json()).toEqual({
            meta: { edition: 'webapp', component: 'asvs', language: 'ALL', version: '3.0' },
            '1.1.1': {
                capec_codes: ['120'],
                description: 'Verify security requirements.',
                level: '1'
            }
        });
    });

    it('preserves extra YAML meta fields without letting data.meta overwrite authoritative endpoint meta', async () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(true);
        vi.spyOn(AsvsService, 'getAsvsData').mockReturnValue({
            meta: {
                edition: 'other',
                component: 'wrong',
                language: 'en',
                version: '1.0',
                layouts: ['cards', 'guide']
            },
            '1.1.1': {
                capec_codes: ['120'],
                description: 'Verify security requirements.',
                level: '1'
            }
        } as unknown as ReturnType<typeof AsvsService.getAsvsData>);

        const response = await GET({ params: { edition: 'webapp', version: '3.0' } } as Parameters<typeof GET>[0]);

        expect(response.status).toBe(200);
        expect(await response.json()).toEqual({
            meta: {
                edition: 'webapp',
                component: 'asvs',
                language: 'ALL',
                version: '3.0',
                layouts: ['cards', 'guide']
            },
            '1.1.1': {
                capec_codes: ['120'],
                description: 'Verify security requirements.',
                level: '1'
            }
        });
    });

    it('throws 404 when edition is missing or invalid', () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(false);
        vi.spyOn(DeckService, 'getLatestEditions').mockReturnValue(['webapp', 'mobileapp']);

        expect(() => GET({ params: { edition: 'unknown', version: '3.0' } } as Parameters<typeof GET>[0])).toThrow();
        expect(() => GET({ params: { edition: '', version: '3.0' } } as Parameters<typeof GET>[0])).toThrow();
    });

    it('throws 404 when version is missing or invalid', () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(false);
        vi.spyOn(DeckService, 'getVersions').mockReturnValue(['2.2', '3.0']);

        expect(() => GET({ params: { edition: 'webapp', version: '1.0' } } as Parameters<typeof GET>[0])).toThrow();
        expect(() => GET({ params: { edition: 'webapp', version: '' } } as Parameters<typeof GET>[0])).toThrow();
    });

    it('throws 500 when ASVS data is empty', () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(true);
        vi.spyOn(AsvsService, 'getAsvsData').mockReturnValue({});

        expect(() => GET({ params: { edition: 'webapp', version: '3.0' } } as Parameters<typeof GET>[0])).toThrow();
    });
});
