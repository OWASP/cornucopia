import { afterEach, describe, expect, it, vi } from 'vitest';
import worker, {
	generateNonce,
	handleRequest,
	isHtmlResponse
} from './script/nonce-worker.js';

const STATIC_NONCE = 'DhcnhD3khTMePgXw';
const BASE64_128_BIT_RE = /^[A-Za-z0-9+/]{22}==$/;

function withUrl(response: Response, url: string): Response {
	Object.defineProperty(response, 'url', { value: url });
	return response;
}

afterEach(() => {
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
});

describe('generateNonce', () => {
	it('generates a 128-bit base64 nonce with unique values per call', () => {
		const first = generateNonce();
		const second = generateNonce();

		expect(first).toMatch(BASE64_128_BIT_RE);
		expect(second).toMatch(BASE64_128_BIT_RE);
		expect(atob(first)).toHaveLength(16);
		expect(atob(second)).toHaveLength(16);
		expect(first).not.toBe(second);
		expect(first).not.toBe(STATIC_NONCE);
	});
});

describe('isHtmlResponse', () => {
	it.each([
		['text/html', true],
		['text/html; charset=utf-8', true],
		['TEXT/HTML; charset=UTF-8', true],
		['application/json; charset=UTF-8', false],
		['application/javascript; charset=utf-8', false],
		['text/plain; note=text/html', false],
		[null, false]
	])('returns %s -> %s', (contentType, expected) => {
		const headers = new Headers();
		if (contentType !== null) {
			headers.set('content-type', contentType);
		}
		expect(isHtmlResponse(new Response('', { headers }))).toBe(expected);
	});
});

describe('handleRequest', () => {
	it.each([
		'https://cornucopia.owasp.org/taxonomy/asvs-5.0',
		'https://cornucopia.owasp.org/taxonomy/asvs-4.0.3',
		'https://cornucopia.owasp.org/taxonomy/capec-3.9',
		'https://cornucopia.owasp.org/edition/webapp/VE2/2.2',
		'https://cornucopia.owasp.org/edition/mobileapp/PC2/2.0',
		'https://cornucopia.owasp.org/api/docs'
	])('rotates CSP nonce on HTML route %s', async (url) => {
		const htmlBody = [
			'<!doctype html><html><head>',
			`<script nonce="${STATIC_NONCE}">console.log("ok")</script>`,
			'<script src="https://ajax.cloudflare.com/cdn-cgi/scripts/a.js"></script>',
			'<script src="https://static.cloudflareinsights.com/beacon.min.js"></script>',
			'<script src="/cdn-cgi/scripts/cloudflare-static/email-decode.min.js"></script>',
			'</head></html>'
		].join('');

		const originResponse = withUrl(
			new Response(htmlBody, {
				status: 200,
				headers: {
					'content-type': 'text/html; charset=utf-8',
					'content-security-policy': `script-src 'self' 'nonce-${STATIC_NONCE}';`,
					'content-security-policy-report-only': `script-src 'nonce-${STATIC_NONCE}';`,
					'content-length': String(htmlBody.length),
					'cache-control': 'public, max-age=300',
					etag: '"v1-html"',
					'last-modified': 'Mon, 28 Dec 2026 00:00:00 GMT',
					via: '1.1 proxy',
					server: 'cloudflare'
				}
			}),
			url
		);

		vi.stubGlobal('fetch', vi.fn().mockResolvedValue(originResponse));

		const response = await worker.fetch(new Request(url, { headers: { Accept: 'text/html' } }));
		const body = await response.text();
		const csp = response.headers.get('content-security-policy') ?? '';
		const cspReportOnly = response.headers.get('content-security-policy-report-only') ?? '';

		const match = csp.match(/'nonce-([^']+)'/);
		expect(match).not.toBeNull();
		const nonce = match![1];

		expect(nonce).toMatch(BASE64_128_BIT_RE);
		expect(nonce).not.toBe(STATIC_NONCE);
		expect(csp).not.toContain(STATIC_NONCE);
		expect(cspReportOnly).toContain(`'nonce-${nonce}'`);
		expect(body).not.toContain(STATIC_NONCE);
		expect(body).toContain(`<script nonce="${nonce}">console.log("ok")</script>`);
		expect(body).toContain(`nonce="${nonce}" src="https://ajax.cloudflare.com`);
		expect(body).toContain(`nonce="${nonce}" src="https://static.cloudflareinsights.com`);
		expect(body).toContain(`cloudflare-static/email-decode.min.js" nonce="${nonce}"`);
		expect(response.headers.get('cf-nonce-generator')).toBe('HIT');
		expect(response.headers.get('content-type')).toBe('text/html; charset=utf-8');
		expect(response.headers.get('cache-control')).toBe('no-store');
		expect(response.headers.get('etag')).toBeNull();
		expect(response.headers.get('last-modified')).toBeNull();
		expect(response.headers.get('via')).toBeNull();
		expect(response.headers.get('server')).toBeNull();
		expect(response.headers.get('content-length')).toBeNull();
	});

	it('passes extensionless JSON API routes through untouched without rewriting', async () => {
		const url = 'https://cornucopia.owasp.org/api/cre/webapp/en';
		const jsonBody = JSON.stringify({ data: STATIC_NONCE });
		const originResponse = withUrl(
			new Response(jsonBody, {
				status: 200,
				headers: {
					'content-type': 'application/json; charset=UTF-8',
					'access-control-allow-origin': '*'
				}
			}),
			url
		);

		vi.stubGlobal('fetch', vi.fn().mockResolvedValue(originResponse));

		const response = await handleRequest(new Request(url));

		expect(response).toBe(originResponse);
		expect(response.headers.get('cf-nonce-generator')).toBeNull();
		expect(await response.text()).toBe(jsonBody);
	});

	it('passes static assets and redirects through untouched', async () => {
		const assetUrl = 'https://cornucopia.owasp.org/_app-v2/immutable/entry/app.js';
		const assetResponse = withUrl(
			new Response('console.log("asset");', {
				status: 200,
				headers: { 'content-type': 'application/javascript; charset=utf-8' }
			}),
			assetUrl
		);
		const redirectUrl = 'https://cornucopia.owasp.org/old-path';
		const redirectResponse = withUrl(
			new Response(null, {
				status: 308,
				headers: { location: 'https://cornucopia.owasp.org/new-path' }
			}),
			redirectUrl
		);

		const fetchMock = vi
			.fn()
			.mockResolvedValueOnce(assetResponse)
			.mockResolvedValueOnce(redirectResponse);
		vi.stubGlobal('fetch', fetchMock);

		const first = await handleRequest(new Request(assetUrl));
		const second = await handleRequest(new Request(redirectUrl));

		expect(first).toBe(assetResponse);
		expect(first.headers.get('cf-nonce-generator')).toBeNull();
		expect(second).toBe(redirectResponse);
		expect(second.status).toBe(308);
		expect(second.headers.get('location')).toBe('https://cornucopia.owasp.org/new-path');
	});

	it.each([
		'https://cornucopia.owasp.org/does-not-exist',
		'https://cornucopia.owasp.org/edition/webapp/VE2/9.9'
	])('rotates CSP nonce and uses /404 headers on 404 HTML page for %s', async (missingUrl) => {
		const origin404 = withUrl(
			new Response('Not Found', {
				status: 404,
				statusText: 'Not Found',
				headers: {
					'content-type': 'text/plain; charset=utf-8',
					'x-origin-only': 'should-not-leak'
				}
			}),
			missingUrl
		);

		const notFoundPageHtml =
			`<div id="breadcrumbs" class="crumbs"></div><a href="./cards">Cards</a><script nonce="${STATIC_NONCE}">init()</script>`;
		const page404 = withUrl(
			new Response(notFoundPageHtml, {
				status: 200,
				headers: {
					'content-type': 'text/html; charset=utf-8',
					'content-security-policy': `script-src 'self' 'nonce-${STATIC_NONCE}';`,
					'cache-control': 'public, max-age=300',
					etag: '"404-etag"',
					'last-modified': 'Mon, 28 Dec 2026 00:00:00 GMT',
					'x-robots-tag': 'noindex',
					'access-control-allow-origin': 'https://cornucopia.owasp.org'
				}
			}),
			'https://cornucopia.owasp.org/404'
		);

		const fetchMock = vi
			.fn()
			.mockResolvedValueOnce(origin404)
			.mockResolvedValueOnce(page404);
		vi.stubGlobal('fetch', fetchMock);

		const response = await handleRequest(
			new Request(missingUrl, { headers: { Accept: 'text/html,application/xhtml+xml' } })
		);
		const body = await response.text();
		const csp = response.headers.get('content-security-policy') ?? '';
		const match = csp.match(/'nonce-([^']+)'/);

		expect(fetchMock).toHaveBeenCalledTimes(2);
		expect(fetchMock).toHaveBeenNthCalledWith(2, 'https://cornucopia.owasp.org/404');
		expect(response.status).toBe(404);
		expect(response.statusText).toBe('Not Found');
		expect(response.headers.get('content-type')).toBe('text/html; charset=utf-8');
		expect(response.headers.get('cache-control')).toBe('no-store');
		expect(response.headers.get('etag')).toBeNull();
		expect(response.headers.get('last-modified')).toBeNull();
		expect(response.headers.get('x-robots-tag')).toBe('noindex');
		expect(response.headers.get('x-origin-only')).toBeNull();
		expect(response.headers.get('cf-nonce-generator')).toBe('HIT');
		expect(match).not.toBeNull();
		expect(match![1]).toMatch(BASE64_128_BIT_RE);
		expect(csp).not.toContain(STATIC_NONCE);
		expect(body).not.toContain(STATIC_NONCE);
		expect(body).toContain(`<script nonce="${match![1]}">init()</script>`);
		expect(body).toContain('href="/cards"');
		expect(body).toContain('id="breadcrumbs" class="hide crumbs"');
	});

	it('does not fetch /404 when client does not accept HTML', async () => {
		const url = 'https://cornucopia.owasp.org/api/missing';
		const origin404 = withUrl(
			new Response('{"error":"not found"}', {
				status: 404,
				headers: { 'content-type': 'application/json; charset=UTF-8' }
			}),
			url
		);

		const fetchMock = vi.fn().mockResolvedValue(origin404);
		vi.stubGlobal('fetch', fetchMock);

		const response = await handleRequest(
			new Request(url, { headers: { Accept: 'application/json' } })
		);

		expect(fetchMock).toHaveBeenCalledTimes(1);
		expect(response).toBe(origin404);
		expect(response.status).toBe(404);
	});

	it.each([
		['https://cornucopia.owasp.org/edition', 'https://cornucopia.owasp.org/cards', 308],
		['https://cornucopia.owasp.org/api/', 'https://cornucopia.owasp.org/api/docs', 308],
		['https://cornucopia.owasp.org/card/ve2', 'https://cornucopia.owasp.org/edition/ve2', 308],
		['https://cornucopia.owasp.org/card', 'https://cornucopia.owasp.org/cards', 308],
		['https://cornucopia.owasp.org/cards/ve2', 'https://cornucopia.owasp.org/cards/VE2', 301]
	])('preserves 404 redirect rule for %s even without text/html origin header', async (fromUrl, expectedLocation, expectedStatus) => {
		const origin404 = withUrl(
			new Response('', { status: 404 }),
			fromUrl
		);
		vi.stubGlobal('fetch', vi.fn().mockResolvedValue(origin404));

		const response = await handleRequest(
			new Request(fromUrl, { headers: { Accept: 'text/html' } })
		);

		expect(response.status).toBe(expectedStatus);
		expect(response.headers.get('location')).toBe(expectedLocation);
	});

	it('re-fetches without validators on 304 for cached HTML and serves a fresh non-cacheable nonce', async () => {
		const url = 'https://cornucopia.owasp.org/taxonomy/asvs-5.0';
		const origin304 = withUrl(
			new Response(null, {
				status: 304,
				statusText: 'Not Modified',
				headers: {
					etag: '"pre-fix-etag"',
					'cache-control': 'public, max-age=300',
					'content-security-policy': `script-src 'self' 'nonce-${STATIC_NONCE}';`
				}
			}),
			url
		);
		const freshHtml = withUrl(
			new Response(`<script nonce="${STATIC_NONCE}">fresh()</script>`, {
				status: 200,
				headers: {
					'content-type': 'text/html; charset=utf-8',
					'content-security-policy': `script-src 'self' 'nonce-${STATIC_NONCE}';`,
					'cache-control': 'public, max-age=300',
					etag: '"pre-fix-etag"',
					'last-modified': 'Mon, 28 Dec 2026 00:00:00 GMT'
				}
			}),
			url
		);

		const fetchMock = vi
			.fn()
			.mockResolvedValueOnce(origin304)
			.mockResolvedValueOnce(freshHtml);
		vi.stubGlobal('fetch', fetchMock);

		const response = await handleRequest(
			new Request(url, {
				headers: {
					Accept: 'text/html',
					'If-None-Match': '"pre-fix-etag"',
					'If-Modified-Since': 'Mon, 28 Dec 2026 00:00:00 GMT'
				}
			})
		);
		const body = await response.text();
		const csp = response.headers.get('content-security-policy') ?? '';
		const match = csp.match(/'nonce-([^']+)'/);

		expect(fetchMock).toHaveBeenCalledTimes(2);
		const retryRequest = fetchMock.mock.calls[1][0] as Request;
		expect(retryRequest.headers.get('if-none-match')).toBeNull();
		expect(retryRequest.headers.get('if-modified-since')).toBeNull();
		expect(response.status).toBe(200);
		expect(response.headers.get('cache-control')).toBe('no-store');
		expect(response.headers.get('etag')).toBeNull();
		expect(response.headers.get('last-modified')).toBeNull();
		expect(response.headers.get('cf-nonce-generator')).toBe('HIT');
		expect(match).not.toBeNull();
		expect(match![1]).toMatch(BASE64_128_BIT_RE);
		expect(body).toContain(`<script nonce="${match![1]}">fresh()</script>`);
		expect(body).not.toContain(STATIC_NONCE);
	});

	it('preserves original 304 headers for confirmed non-HTML responses such as SVGs', async () => {
		const url = 'https://cornucopia.owasp.org/images/card.svg';
		const origin304 = withUrl(
			new Response(null, {
				status: 304,
				statusText: 'Not Modified',
				headers: {
					etag: '"svg-v2"',
					'cache-control': 'public, max-age=3600',
					'content-security-policy': "default-src 'none'; style-src 'self';"
				}
			}),
			url
		);
		const fullSvg = withUrl(
			new Response('<svg></svg>', {
				status: 200,
				headers: {
					'content-type': 'image/svg+xml'
				}
			}),
			url
		);

		const fetchMock = vi
			.fn()
			.mockResolvedValueOnce(origin304)
			.mockResolvedValueOnce(fullSvg);
		vi.stubGlobal('fetch', fetchMock);

		const response = await handleRequest(
			new Request(url, { headers: { 'If-None-Match': '"svg-v2"' } })
		);

		expect(fetchMock).toHaveBeenCalledTimes(2);
		expect(response).toBe(origin304);
		expect(response.status).toBe(304);
		expect(response.headers.get('content-security-policy')).toBe(
			"default-src 'none'; style-src 'self';"
		);
		expect(response.headers.get('etag')).toBe('"svg-v2"');
	});

	it('returns non-HTML 304 responses immediately when Content-Type is already present', async () => {
		const url = 'https://cornucopia.owasp.org/images/card.svg';
		const origin304 = withUrl(
			new Response(null, {
				status: 304,
				statusText: 'Not Modified',
				headers: {
					'content-type': 'image/svg+xml',
					etag: '"svg-v2"',
					'content-security-policy': "default-src 'none';"
				}
			}),
			url
		);

		const fetchMock = vi.fn().mockResolvedValue(origin304);
		vi.stubGlobal('fetch', fetchMock);

		const response = await handleRequest(
			new Request(url, { headers: { 'If-None-Match': '"svg-v2"' } })
		);

		expect(fetchMock).toHaveBeenCalledTimes(1);
		expect(response).toBe(origin304);
		expect(response.headers.get('content-security-policy')).toBe("default-src 'none';");
	});

	it('sets no-store and removes validators on HEAD HTML responses', async () => {
		const url = 'https://cornucopia.owasp.org/taxonomy/asvs-5.0';
		const headOrigin = withUrl(
			new Response(null, {
				status: 200,
				headers: {
					'content-type': 'text/html; charset=utf-8',
					'content-security-policy': `script-src 'self' 'nonce-${STATIC_NONCE}';`,
					'cache-control': 'public, max-age=300',
					etag: '"head-etag"',
					'last-modified': 'Mon, 28 Dec 2026 00:00:00 GMT'
				}
			}),
			url
		);

		vi.stubGlobal('fetch', vi.fn().mockResolvedValue(headOrigin));

		const response = await handleRequest(new Request(url, { method: 'HEAD' }));

		expect(response.status).toBe(200);
		expect(response.headers.get('cache-control')).toBe('no-store');
		expect(response.headers.get('etag')).toBeNull();
		expect(response.headers.get('last-modified')).toBeNull();
		expect(response.headers.get('cf-nonce-generator')).toBe('HIT');
		expect(response.headers.get('content-security-policy')).not.toContain(STATIC_NONCE);
	});

	it('re-fetches without Range when origin returns 206 Partial Content for HTML', async () => {
		const url = 'https://cornucopia.owasp.org/taxonomy/asvs-5.0';
		const partialHtml = withUrl(
			new Response(`<script nonce="${STATIC_NONCE}">`, {
				status: 206,
				headers: {
					'content-type': 'text/html; charset=utf-8',
					'content-range': 'bytes 0-31/100',
					'content-security-policy': `script-src 'self' 'nonce-${STATIC_NONCE}';`
				}
			}),
			url
		);
		const fullHtml = withUrl(
			new Response(`<script nonce="${STATIC_NONCE}">full()</script>`, {
				status: 200,
				headers: {
					'content-type': 'text/html; charset=utf-8',
					'content-security-policy': `script-src 'self' 'nonce-${STATIC_NONCE}';`
				}
			}),
			url
		);

		const fetchMock = vi
			.fn()
			.mockResolvedValueOnce(partialHtml)
			.mockResolvedValueOnce(fullHtml);
		vi.stubGlobal('fetch', fetchMock);

		const response = await handleRequest(
			new Request(url, { headers: { Accept: 'text/html', Range: 'bytes=0-31' } })
		);
		const body = await response.text();
		const csp = response.headers.get('content-security-policy') ?? '';
		const match = csp.match(/'nonce-([^']+)'/);

		expect(fetchMock).toHaveBeenCalledTimes(2);
		const retryRequest = fetchMock.mock.calls[1][0] as Request;
		expect(retryRequest.headers.get('range')).toBeNull();
		expect(response.status).toBe(200);
		expect(response.headers.get('content-range')).toBeNull();
		expect(response.headers.get('cf-nonce-generator')).toBe('HIT');
		expect(match).not.toBeNull();
		expect(match![1]).toMatch(BASE64_128_BIT_RE);
		expect(body).toContain(`<script nonce="${match![1]}">full()</script>`);
		expect(body).not.toContain(STATIC_NONCE);
	});

	it('strips CSP headers when unconditional retry for a 304 also returns 304', async () => {
		const url = 'https://cornucopia.owasp.org/taxonomy/asvs-5.0';
		const origin304 = withUrl(
			new Response(null, {
				status: 304,
				statusText: 'Not Modified',
				headers: {
					etag: '"v1-html"',
					'content-security-policy': `script-src 'self' 'nonce-${STATIC_NONCE}';`,
					'content-security-policy-report-only': `script-src 'nonce-${STATIC_NONCE}';`
				}
			}),
			url
		);
		const retry304 = withUrl(
			new Response(null, {
				status: 304,
				statusText: 'Not Modified',
				headers: {
					etag: '"v1-html"',
					'content-security-policy': `script-src 'self' 'nonce-${STATIC_NONCE}';`
				}
			}),
			url
		);

		const fetchMock = vi
			.fn()
			.mockResolvedValueOnce(origin304)
			.mockResolvedValueOnce(retry304);
		vi.stubGlobal('fetch', fetchMock);

		const response = await handleRequest(
			new Request(url, { headers: { 'If-None-Match': '"v1-html"' } })
		);

		expect(fetchMock).toHaveBeenCalledTimes(2);
		expect(response.status).toBe(304);
		expect(response.statusText).toBe('Not Modified');
		expect(response.body).toBeNull();
		expect(response.headers.get('content-security-policy')).toBeNull();
		expect(response.headers.get('content-security-policy-report-only')).toBeNull();
		expect(response.headers.get('etag')).toBe('"v1-html"');
	});

	it('strips CSP headers on HTML or unknown-type 304 responses when no retry occurs', async () => {
		const url = 'https://cornucopia.owasp.org/taxonomy/asvs-5.0';
		const origin304 = withUrl(
			new Response(null, {
				status: 304,
				statusText: 'Not Modified',
				headers: {
					etag: '"v1-html"',
					'content-security-policy': `script-src 'self' 'nonce-${STATIC_NONCE}';`,
					'content-security-policy-report-only': `script-src 'nonce-${STATIC_NONCE}';`
				}
			}),
			url
		);

		const fetchMock = vi.fn().mockResolvedValue(origin304);
		vi.stubGlobal('fetch', fetchMock);

		const response = await handleRequest(new Request(url));

		expect(fetchMock).toHaveBeenCalledTimes(1);
		expect(response.status).toBe(304);
		expect(response.body).toBeNull();
		expect(response.headers.get('content-security-policy')).toBeNull();
		expect(response.headers.get('content-security-policy-report-only')).toBeNull();
		expect(response.headers.get('etag')).toBe('"v1-html"');
	});

	it('strips CSP headers when Range retry for HTML 206 returns 304', async () => {
		const url = 'https://cornucopia.owasp.org/taxonomy/asvs-5.0';
		const partialHtml = withUrl(
			new Response(`<script nonce="${STATIC_NONCE}">`, {
				status: 206,
				headers: {
					'content-type': 'text/html; charset=utf-8',
					'content-range': 'bytes 0-31/100',
					'content-security-policy': `script-src 'self' 'nonce-${STATIC_NONCE}';`
				}
			}),
			url
		);
		const retry304 = withUrl(
			new Response(null, {
				status: 304,
				statusText: 'Not Modified',
				headers: {
					etag: '"v1-html"',
					'content-security-policy': `script-src 'self' 'nonce-${STATIC_NONCE}';`,
					'content-security-policy-report-only': `script-src 'nonce-${STATIC_NONCE}';`
				}
			}),
			url
		);

		const fetchMock = vi
			.fn()
			.mockResolvedValueOnce(partialHtml)
			.mockResolvedValueOnce(retry304);
		vi.stubGlobal('fetch', fetchMock);

		const response = await handleRequest(
			new Request(url, { headers: { Accept: 'text/html', Range: 'bytes=0-31' } })
		);

		expect(fetchMock).toHaveBeenCalledTimes(2);
		expect(response.status).toBe(304);
		expect(response.body).toBeNull();
		expect(response.headers.get('content-security-policy')).toBeNull();
		expect(response.headers.get('content-security-policy-report-only')).toBeNull();
		expect(response.headers.get('etag')).toBe('"v1-html"');
	});

	it('passes non-HTML 206 Partial Content responses through untouched', async () => {
		const url = 'https://cornucopia.owasp.org/downloads/deck.pdf';
		const partialPdf = withUrl(
			new Response('PDF-PART', {
				status: 206,
				headers: {
					'content-type': 'application/pdf',
					'content-range': 'bytes 0-7/100'
				}
			}),
			url
		);

		const fetchMock = vi.fn().mockResolvedValue(partialPdf);
		vi.stubGlobal('fetch', fetchMock);

		const response = await handleRequest(
			new Request(url, { headers: { Range: 'bytes=0-7' } })
		);

		expect(fetchMock).toHaveBeenCalledTimes(1);
		expect(response).toBe(partialPdf);
		expect(response.status).toBe(206);
		expect(response.headers.get('content-range')).toBe('bytes 0-7/100');
	});
});

