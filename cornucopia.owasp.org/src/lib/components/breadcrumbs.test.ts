import { describe, expect, it } from 'vitest';
import {
    generateBreadcrumbHref,
    generateBreadcrumbName,
    isCardCodeCrumb,
    parseBreadcrumbParts,
} from './breadcrumbs';

describe('breadcrumbs helpers', () => {
    it('strips trailing slashes so trailing empty segments never become bogus Home crumbs', () => {
        expect(parseBreadcrumbParts('/')).toEqual(['']);
        expect(parseBreadcrumbParts('///')).toEqual(['']);
        expect(parseBreadcrumbParts('/edition/webapp/VE3/3.0/en/')).toEqual([
            '',
            'edition',
            'webapp',
            'VE3',
            '3.0',
            'en',
        ]);
        expect(parseBreadcrumbParts('/author/johan-sydseter')).toEqual([
            '',
            'author',
            'johan-sydseter',
        ]);
    });

    it('generates trailing-slash-free hrefs for non-root breadcrumb segments', () => {
        const editionParts = parseBreadcrumbParts('/edition/webapp/VE3/3.0/en/');
        expect(generateBreadcrumbHref(editionParts, 0)).toBe('/');
        expect(generateBreadcrumbHref(editionParts, 1)).toBe('/edition');
        expect(generateBreadcrumbHref(editionParts, 2)).toBe('/edition/webapp');
        expect(generateBreadcrumbHref(editionParts, 3)).toBe('/edition/webapp/VE3');
        expect(generateBreadcrumbHref(editionParts, 4)).toBe('/edition/webapp/VE3/3.0');
        expect(generateBreadcrumbHref(editionParts, 5)).toBe('/edition/webapp/VE3/3.0/en');

        const authorParts = parseBreadcrumbParts('/author/johan-sydseter');
        expect(generateBreadcrumbHref(authorParts, 1)).toBe('/author');
        expect(generateBreadcrumbHref(authorParts, 2)).toBe('/author/johan-sydseter');
    });

    it('formats breadcrumb display names for root and slug segments', () => {
        expect(generateBreadcrumbName('', 0)).toBe('Home');
        expect(generateBreadcrumbName('', 2)).toBe('Home');
        expect(generateBreadcrumbName('how-to-play', 1)).toBe('how to play');
        expect(generateBreadcrumbName('johan-sydseter', 2)).toBe('johan sydseter');
    });

    it('identifies card code segments under both /cards/[card] and /edition/[edition]/[card]', () => {
        const cardParts = parseBreadcrumbParts('/cards/ve2');
        expect(isCardCodeCrumb(cardParts, 1)).toBe(false);
        expect(isCardCodeCrumb(cardParts, 2)).toBe(true);

        const editionParts = parseBreadcrumbParts('/edition/webapp/ve2/3.0/en');
        expect(isCardCodeCrumb(editionParts, 2)).toBe(false);
        expect(isCardCodeCrumb(editionParts, 3)).toBe(true);
        expect(isCardCodeCrumb(editionParts, 4)).toBe(false);
    });
});
