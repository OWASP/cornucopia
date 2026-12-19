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

    it('returns CAPEC data with capec metadata even when the YAML metadata says asvs', async () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(true);
        vi.spyOn(CapecService, 'getCapecData').mockReturnValue({
            meta: { edition: 'webapp', component: 'asvs', language: 'ALL', version: '3.0' },
            54: { owasp_asvs: ['4.3.2'] }
        } as unknown as ReturnType<typeof CapecService.getCapecData>);

        const response = await GET({ params: { edition: 'webapp', version: '3.0' } } as unknown);

        expect(response.status).toBe(200);
        expect(response.headers.get('content-type')).toContain('application/json');
        expect(await response.json()).toEqual({
            meta: { edition: 'webapp', component: 'capec', language: 'ALL', version: '3.0' },
            54: { owasp_asvs: ['4.3.2'] }
        });
    });

    it('throws 404 when edition is invalid', () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(false);
        vi.spyOn(DeckService, 'getLatestEditions').mockReturnValue(['webapp', 'mobileapp']);

        expect(() => GET({ params: { edition: 'unknown', version: '3.0' } } as unknown)).toThrow();
    });

    it('throws 404 when version is invalid', () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(false);
        vi.spyOn(DeckService, 'getVersions').mockReturnValue(['3.0']);

        expect(() => GET({ params: { edition: 'webapp', version: '1.0' } } as unknown)).toThrow();
    });

    it('throws 500 when no CAPEC data is found', () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(true);
        vi.spyOn(CapecService, 'getCapecData').mockReturnValue(
            {} as unknown as ReturnType<typeof CapecService.getCapecData>
        );

        expect(() => GET({ params: { edition: 'webapp', version: '3.0' } } as unknown)).toThrow();
    });
});
