import { describe, expect, it } from 'vitest';
import { getCardBrowserUrl } from './cardBrowserUrl';

describe('getCardBrowserUrl', () => {
    it('returns empty string when target card or card url is missing', () => {
        expect(getCardBrowserUrl(undefined)).toBe('');
        expect(getCardBrowserUrl({ url: '' })).toBe('');
    });

    it('appends #card or #card-face without inserting a trailing slash before the hash', () => {
        expect(getCardBrowserUrl({ url: '/edition/webapp/VE3/3.0/en' })).toBe(
            '/edition/webapp/VE3/3.0/en#card'
        );
        expect(getCardBrowserUrl({ url: '/edition/webapp/VE3/3.0/en/' }, '#card-face')).toBe(
            '/edition/webapp/VE3/3.0/en#card-face'
        );
    });
});
