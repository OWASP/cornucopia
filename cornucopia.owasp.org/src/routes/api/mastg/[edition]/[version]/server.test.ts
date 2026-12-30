import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { GET } from './+server';
import { DeckService } from '$lib/services/deckService';
import { MastgService } from '$lib/services/mastgService';

describe('GET /api/mastg/[edition]/[version]', () => {
    beforeEach(() => {
        vi.restoreAllMocks();
    });

    afterEach(() => {
        vi.restoreAllMocks();
    });

    it('returns MASTG mapping data for a valid edition and version', async () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(true);
        vi.spyOn(MastgService, 'getMastgData').mockReturnValue({
            meta: { edition: 'mobileapp', component: 'mastg', language: 'ALL', version: '2.0' },
            '0200': { owasp_maswe: ['0002'] }
        });

        const response = await GET({ params: { edition: 'mobileapp', version: '2.0' } } as unknown);

        expect(response.status).toBe(200);
        expect(response.headers.get('content-type')).toContain('application/json');
        expect(await response.json()).toEqual({
            meta: { edition: 'mobileapp', component: 'mastg', language: 'ALL', version: '2.0' },
            '0200': { owasp_maswe: ['0002'] }
        });
    });

    it('throws 404 when edition is invalid', () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(false);
        vi.spyOn(DeckService, 'getLatestEditions').mockReturnValue(['webapp', 'mobileapp']);

        expect(() => GET({ params: { edition: 'unknown', version: '2.0' } } as unknown)).toThrow();
    });

    it('throws 404 when version is invalid', () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(false);
        vi.spyOn(DeckService, 'getVersions').mockReturnValue(['1.1', '2.0']);

        expect(() => GET({ params: { edition: 'mobileapp', version: '1.0' } } as unknown)).toThrow();
    });

    it('throws 404 for an edition without MASTG mapping data', () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        const getMastgData = vi.spyOn(MastgService, 'getMastgData');

        expect(() => GET({ params: { edition: 'webapp', version: '3.0' } } as unknown)).toThrow();
        expect(getMastgData).not.toHaveBeenCalled();
    });

    it('throws 404 for a version without MASTG mapping data', () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(true);
        const getMastgData = vi.spyOn(MastgService, 'getMastgData');

        expect(() => GET({ params: { edition: 'mobileapp', version: '1.1' } } as unknown)).toThrow();
        expect(getMastgData).not.toHaveBeenCalled();
    });

    it('throws 500 when MASTG data is empty', () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(true);
        vi.spyOn(MastgService, 'getMastgData').mockReturnValue({});

        expect(() => GET({ params: { edition: 'mobileapp', version: '2.0' } } as unknown)).toThrow();
    });

    it('prevents YAML meta from overwriting endpoint meta while preserving extra meta fields', async () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(true);
        vi.spyOn(MastgService, 'getMastgData').mockReturnValue({
            meta: {
                edition: 'wrong-edition',
                component: 'wrong-component',
                language: 'en',
                version: '1.0',
                source: 'owasp-mastg'
            },
            '0200': { owasp_maswe: ['0002'] }
        });

        const response = await GET({ params: { edition: 'mobileapp', version: '2.0' } } as never);
        expect(response.status).toBe(200);
        expect(await response.json()).toEqual({
            meta: {
                edition: 'mobileapp',
                component: 'mastg',
                language: 'ALL',
                version: '2.0',
                source: 'owasp-mastg'
            },
            '0200': { owasp_maswe: ['0002'] }
        });
    });

    it('ignores non-object YAML meta and throws 500 when data has only meta or is not a plain object', async () => {
        vi.spyOn(DeckService, 'hasEdition').mockReturnValue(true);
        vi.spyOn(DeckService, 'hasVersion').mockReturnValue(true);
        const spy = vi.spyOn(MastgService, 'getMastgData');

        spy.mockReturnValueOnce({ meta: null, '0200': { owasp_maswe: ['0002'] } });
        const res = await GET({ params: { edition: 'mobileapp', version: '2.0' } } as never);
        expect(await res.json()).toEqual({
            meta: { edition: 'mobileapp', component: 'mastg', language: 'ALL', version: '2.0' },
            '0200': { owasp_maswe: ['0002'] }
        });

        spy.mockReturnValueOnce({ meta: { edition: 'mobileapp', component: 'mastg' } });
        expect(() => GET({ params: { edition: 'mobileapp', version: '2.0' } } as never)).toThrow();

        spy.mockReturnValueOnce([] as unknown as Record<string, unknown>);
        expect(() => GET({ params: { edition: 'mobileapp', version: '2.0' } } as never)).toThrow();
    });
});
