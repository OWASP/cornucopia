const STATIC_NONCE_PATTERN = /DhcnhD3khTMePgXw/gi;
// OWASP ASVS 5.0 V3.4.3 / V11.5 and W3C CSP3 require at least 128 bits (16 bytes) of nonce entropy.
const NONCE_BYTE_LENGTH = 16;

/**
 * Generate a cryptographically secure 128-bit base64 CSP nonce.
 * @returns {string}
 */
export function generateNonce() {
  const bytes = new Uint8Array(NONCE_BYTE_LENGTH);
  crypto.getRandomValues(bytes);
  return btoa(String.fromCharCode(...bytes));
}

/**
 * Check whether a response carries an HTML Content-Type media type.
 * @param {Response} response
 * @returns {boolean}
 */
export function isHtmlResponse(response) {
  const contentType = response.headers.get("content-type");
  if (typeof contentType !== "string") {
    return false;
  }
  return contentType.split(";")[0].trim().toLowerCase() === "text/html";
}

/**
 * @param {Response} resp
 * @param {Request} request
 * @returns {Promise<Response>}
 */
export async function fetchAndStreamNotFoundPage(resp, request) {
  const { status, statusText } = resp;
  const requestUrl = resp.url || request.url;
  const pathArray = requestUrl.split("/");
  const protocol = pathArray[0];
  const host = pathArray[2];
  const path = pathArray[pathArray.length - 1];
  const url = protocol + "//" + host + "/404";

  if (/\/edition\/?$/i.test(requestUrl)) {
    return Response.redirect(protocol + "//" + host + "/cards", 308);
  }
  if (/\/api\/?$/i.test(requestUrl)) {
    return Response.redirect(protocol + "//" + host + "/api/docs", 308);
  }
  if (/\/card\/[a-z]*.*/i.test(requestUrl)) {
    return Response.redirect(requestUrl.replace(/\/card\//i, "/edition/"), 308);
  }
  if (/\/card\/?$/i.test(requestUrl)) {
    return Response.redirect(protocol + "//" + host + "/cards", 308);
  }

  if (
    /\/cards\/[a-z]/i.test(requestUrl) &&
    (/[a-z]/.test(path) || /[A-Z]/.test(pathArray[pathArray.length - 2]))
  ) {
    return Response.redirect(protocol + "//" + host + "/cards/" + path.toUpperCase(), 301);
  }

  const response = await fetch(url);
  const html = (await response.text())
    .replace(/\.\//gi, "/")
    .replace(/id="breadcrumbs" class="/gi, 'id="breadcrumbs" class="hide ');

  const notFoundResponse = new Response(html, {
    status,
    statusText,
    headers: response.headers,
  });

  return generateNonceForResponse(notFoundResponse);
}

/**
 * @param {Request} request
 * @returns {boolean}
 */
export function isHTMLContentTypeAccepted(request) {
  const acceptHeader = request.headers.get("Accept");
  return (
    typeof acceptHeader === "string" && acceptHeader.toLowerCase().includes("text/html")
  );
}

/**
 * Respond to the request.
 * @param {Request} request
 * @returns {Promise<Response>}
 */
export async function handleRequest(request) {
  let originresponse = await fetch(request, {
    redirect: "manual",
  });

  if (originresponse.status === 404 && isHTMLContentTypeAccepted(request)) {
    return fetchAndStreamNotFoundPage(originresponse, request);
  }

  if (originresponse.status === 304) {
    return generateNonceForResponse(originresponse);
  }

  if (!isHtmlResponse(originresponse)) {
    return originresponse;
  }

  if (originresponse.status === 206 && request.headers.has("range")) {
    const fullHeaders = new Headers(request.headers);
    fullHeaders.delete("range");
    originresponse = await fetch(new Request(request, { headers: fullHeaders }), {
      redirect: "manual",
    });
    if (originresponse.status !== 304 && !isHtmlResponse(originresponse)) {
      return originresponse;
    }
  }

  return generateNonceForResponse(originresponse);
}

/**
 * @param {Response} originresponse
 * @returns {Promise<Response>}
 */
export async function generateNonceForResponse(originresponse) {
  if (originresponse.status === 304) {
    const headers = new Headers();
    for (const [header, value] of originresponse.headers.entries()) {
      const lowerHeader = header.toLowerCase();
      if (
        lowerHeader === "via" ||
        lowerHeader === "server" ||
        lowerHeader === "content-security-policy" ||
        lowerHeader === "content-security-policy-report-only"
      ) {
        continue;
      }
      headers.append(header, value);
    }
    return new Response(null, {
      status: originresponse.status,
      statusText: originresponse.statusText,
      headers,
    });
  }

  const nonce = generateNonce();

  const html = (await originresponse.text())
    .replace(STATIC_NONCE_PATTERN, nonce)
    .replace(
      'src="https://ajax.cloudflare.com',
      `nonce="${nonce}" src="https://ajax.cloudflare.com`
    )
    .replace(
      'src="https://static.cloudflareinsights.com',
      `nonce="${nonce}" src="https://static.cloudflareinsights.com`
    )
    .replace(
      'cloudflare-static/email-decode.min.js"',
      `cloudflare-static/email-decode.min.js" nonce="${nonce}"`
    );

  const headers = new Headers();
  for (const [header, value] of originresponse.headers.entries()) {
    const lowerHeader = header.toLowerCase();
    if (
      lowerHeader === "via" ||
      lowerHeader === "server" ||
      lowerHeader === "content-length"
    ) {
      continue;
    }

    const updatedValue =
      lowerHeader === "content-security-policy" ||
      lowerHeader === "content-security-policy-report-only"
        ? value.replace(STATIC_NONCE_PATTERN, nonce)
        : value;

    headers.append(header, updatedValue);
  }
  headers.set("cf-nonce-generator", "HIT");

  return new Response(html, {
    status: originresponse.status,
    statusText: originresponse.statusText,
    headers,
  });
}

export default {
  /**
   * @param {Request} request
   * @returns {Promise<Response>}
   */
  async fetch(request) {
    return handleRequest(request);
  },
};


