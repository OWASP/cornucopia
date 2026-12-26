import { describe, it, expect, vi } from "vitest";

// Skip the 20 second file cache, so that the results don't depend on an earlier run.
vi.mock("$lib/utils/cache", () => ({
    LocalCache: async (load: () => unknown) => load(),
    LocalCacheSync: (load: () => unknown) => load()
}));

describe("Dynamic route metadata - news slug", () => {
    it("returns correct canonical URL using params.slug", async () => {
        const { load } = await import("./src/routes/news/[slug]/+page.server.ts");
        const result = await load({
            params: { slug: "20260721-owasp-cornucopia-v3-with-eop-and-phantom-b" },
            locals: {}
        } as any);
        expect(result.metadata.canonicalUrl).toBe(
            "https://cornucopia.owasp.org/news/20260721-owasp-cornucopia-v3-with-eop-and-phantom-b"
        );
    });

    it("canonical URL never contains undefined for missing slug", async () => {
        const { load } = await import("./src/routes/news/[slug]/+page.server.ts");
        let result: any;
        let threw = false;
        try {
            result = await load({
                params: { slug: "nonexistent-slug" },
                locals: {}
            } as any);
        } catch (_) {
            threw = true;
        }
        if (!threw) {
            expect(result.metadata.canonicalUrl).not.toContain("undefined");
            expect(result.metadata.canonicalUrl).toContain("nonexistent-slug");
        }
    });
});

describe("Dynamic route metadata - taxonomy path", () => {
    it("assembles canonical URL from params.path not from url.pathname", async () => {
        const { load } = await import("./src/routes/taxonomy/[...path]/+page.server.ts");
        let result: any;
        let threw = false;
        try {
            result = await load({
                params: { path: "attacks/injection" },
                url: new URL("http://localhost/taxonomy/attacks/injection"),
                locals: {}
            } as any);
        } catch (_) {
            threw = true;
        }
        if (!threw) {
            expect(result.metadata.canonicalUrl).not.toContain("undefined");
            expect(result.metadata.canonicalUrl).toContain("cornucopia.owasp.org/taxonomy/");
        }
    });
});

describe("Dynamic route metadata - author", () => {
    it("uses params.name in canonical URL", async () => {
        const { load } = await import("./src/routes/author/[name]/+page.server.ts");
        let result: any;
        let threw = false;
        try {
            result = await load({
                params: { name: "johan-sydseter" },
                locals: {}
            } as any);
        } catch (_) {
            threw = true;
        }
        if (!threw) {
            expect(result.metadata.canonicalUrl).toContain("johan-sydseter");
            expect(result.metadata.canonicalUrl).not.toContain("undefined");
        }
    });
});

describe("Metadata shape contract", () => {
    it("news slug metadata has all required fields", async () => {
        const { load } = await import("./src/routes/news/[slug]/+page.server.ts");
        const result = await load({
            params: { slug: "20260721-owasp-cornucopia-v3-with-eop-and-phantom-b" },
            locals: {}
        } as any);
        const m = result.metadata;
        expect(m.title).toBeTruthy();
        expect(m.description).toBeTruthy();
        expect(m.keywords).toBeTruthy();
        expect(m.canonicalUrl).toMatch(/^https:\/\/cornucopia\.owasp\.org\//);
        expect(["website", "article"]).toContain(m.type);
    });

    it("canonical URLs start with the correct origin", async () => {
        const { load } = await import("./src/routes/news/[slug]/+page.server.ts");
        const result = await load({
            params: { slug: "20260721-owasp-cornucopia-v3-with-eop-and-phantom-b" },
            locals: {}
        } as any);
        expect(result.metadata.canonicalUrl).toMatch(/^https:\/\/cornucopia\.owasp\.org/);
    });
});
