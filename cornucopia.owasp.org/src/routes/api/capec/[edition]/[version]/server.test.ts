import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { GET } from './+server';
import { DeckService } from '$lib/services/deckService';
import { CapecService } from '$lib/services/capecService';

describe('GET /api/capec/[edition]/[version]', () => {
    beforeEach(() => {
        vi.restoreAllMocks();
    });

    afterEach(() => {
        vi.restoreAllMocks();
    });

    it('returns CAPEC mapping data with component capec for a valid edition and version', async () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(true);
        vi.spyOn(CapecService, 'getCapecData').mockReturnValue({
            1: { name: 'CAPEC 1', owasp_asvs: ['13.2.2'] }
        });

        const response = await GET({ params: { edition: 'webapp', version: '3.0' } } as Parameters<typeof GET>[0]);

        expect(response.status).toBe(200);
        expect(response.headers.get('content-type')).toContain('application/json');
        expect(await response.json()).toEqual({
            meta: { edition: 'webapp', component: 'capec', language: 'ALL', version: '3.0' },
            1: { name: 'CAPEC 1', owasp_asvs: ['13.2.2'] }
        });
    });

    it('does not let data.meta overwrite endpoint meta fields such as component', async () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(true);
        vi.spyOn(CapecService, 'getCapecData').mockReturnValue({
            meta: {
                edition: 'other',
                component: 'asvs',
                language: 'en',
                version: '1.0',
                layouts: ['cards']
            },
            1: { name: 'CAPEC 1', owasp_asvs: ['13.2.2'] }
        } as unknown as ReturnType<typeof CapecService.getCapecData>);

        const response = await GET({ params: { edition: 'webapp', version: '3.0' } } as Parameters<typeof GET>[0]);

        expect(response.status).toBe(200);
        expect(await response.json()).toEqual({
            meta: {
                edition: 'webapp',
                component: 'capec',
                language: 'ALL',
                version: '3.0',
                layouts: ['cards']
            },
            1: { name: 'CAPEC 1', owasp_asvs: ['13.2.2'] }
        });
    });

    it('throws 404 when edition is invalid', () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(false);
        vi.spyOn(DeckService, 'getLatestEditions').mockReturnValue(['webapp', 'mobileapp']);

        expect(() => GET({ params: { edition: 'unknown', version: '3.0' } } as Parameters<typeof GET>[0])).toThrow();
    });

    it('throws 404 when version is invalid', () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(false);
        vi.spyOn(DeckService, 'getVersions').mockReturnValue(['2.2', '3.0']);

        expect(() => GET({ params: { edition: 'webapp', version: '1.0' } } as Parameters<typeof GET>[0])).toThrow();
    });

    it('throws 500 when CAPEC data is empty', () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(true);
        vi.spyOn(CapecService, 'getCapecData').mockReturnValue({});

        expect(() => GET({ params: { edition: 'webapp', version: '3.0' } } as Parameters<typeof GET>[0])).toThrow();
    });
});
