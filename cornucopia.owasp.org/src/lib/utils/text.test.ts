import { describe, expect, it } from 'vitest';
import { Text } from './text';

describe('Text', () => {
    it('capitalizes each word except "and" and "of"', () => {
        expect(Text.Capitalize('denial of service and more')).toBe('Denial of Service and More');
    });

    it('keeps repeated spaces when capitalizing', () => {
        expect(Text.Capitalize('data  validation')).toBe('Data  Validation');
    });

    it('replaces hyphens and capitalizes in Format', () => {
        expect(Text.Format('session-management')).toBe('Session Management');
    });

    it('replaces hyphens without capitalizing in FormatPlain', () => {
        expect(Text.FormatPlain('session-management')).toBe('session management');
    });

    it('converts to title case', () => {
        expect(Text.convertToTitleCase('DATA VALIDATION')).toBe('Data Validation');
    });

    it('formats a YYYYMMDD date', () => {
        expect(Text.FormatDate('20201219')).toBe('19 Dec, 2020');
    });

    it('formats a Date with its UTC time', () => {
        const date = new Date(2026, 11, 24, 12, 5, 7);
        const utcTime = `${date.getUTCHours()}:${date.getUTCMinutes()}:${date.getUTCSeconds()}`;
        expect(Text.FormatDateAsDate(date)).toBe(`24 Dec, 2026 ${utcTime} UTC`);
    });

    it('strips the protocol from a link', () => {
        expect(Text.DisplayLink(' https://owasp.org ')).toBe('owasp.org');
        expect(Text.DisplayLink('http://owasp.org')).toBe('owasp.org');
        expect(Text.DisplayLink('HTTPS://owasp.org')).toBe('owasp.org');
    });

    it('keeps http, https, and :// outside the leading scheme', () => {
        expect(Text.DisplayLink('https://httpbin.org')).toBe('httpbin.org');
        expect(Text.DisplayLink('https://example.com/learn-http-and-https')).toBe('example.com/learn-http-and-https');
        expect(Text.DisplayLink('https://example.com?next=ftp://other.com')).toBe('example.com?next=ftp://other.com');
    });

    it.each([
        Text.Capitalize,
        Text.Format,
        Text.FormatPlain,
        Text.convertToTitleCase,
        Text.FormatDate,
        Text.DisplayLink,
    ])('returns an empty string for empty input (%o)', (format) => {
        expect(format.call(Text, '')).toBe('');
    });

    it('returns an empty string for a missing date', () => {
        expect(Text.FormatDateAsDate(undefined as unknown as Date)).toBe('');
    });
});
