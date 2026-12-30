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

    it('formats a Date with its UTC date and zero-padded UTC time', () => {
        const date = new Date('2026-12-31T01:05:07Z');
        expect(Text.FormatDateAsDate(date)).toBe('31 Dec, 2026 01:05:07 UTC');
    });

    it('uses UTC date across timezone day, month, and year boundaries', () => {
        const originalTz = process.env.TZ;
        try {
            process.env.TZ = 'Asia/Kolkata';
            expect(Text.FormatDateAsDate(new Date('2026-12-31T23:30:00Z'))).toBe('31 Dec, 2026 23:30:00 UTC');

            process.env.TZ = 'America/New_York';
            expect(Text.FormatDateAsDate(new Date('2026-12-31T01:05:07Z'))).toBe('31 Dec, 2026 01:05:07 UTC');
        } finally {
            if (originalTz === undefined) {
                delete process.env.TZ;
            } else {
                process.env.TZ = originalTz;
            }
        }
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
