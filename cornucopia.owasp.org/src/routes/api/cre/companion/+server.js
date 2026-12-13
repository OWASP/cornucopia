export function GET() {
    return Response.json({
        meta: {
            edition: "OWASP Cornucopia Companion Edition",
            component: "cards",
            language: "en",
            languages: ["en"],
            version: "1.0"
        }
    });
}
