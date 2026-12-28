import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const { localCacheMock } = vi.hoisted(() => ({
    localCacheMock: vi.fn(async (fn: () => unknown) => fn()),
}));

vi.mock("$lib/utils/cache", () => ({
    LocalCache: localCacheMock,
    LocalCacheSync: vi.fn((fn: () => unknown) => fn()),
}));

import * as controllerModule from "../../../domain/blogpost/blogpostController.js";
import { load } from "./+page.server";

describe("news/[slug] +page.server load", () => {
    beforeEach(() => {
        vi.restoreAllMocks();
        localCacheMock.mockClear();
        localCacheMock.mockImplementation(async (fn: () => unknown) => fn());
    });

    afterEach(() => {
        vi.restoreAllMocks();
    });

    it("preserves explicit front-matter title verbatim in metadata and uses fixed 'posts' cache key", async () => {
        vi.spyOn(controllerModule, "getBlogposts").mockReturnValue([
            {
                title: "OWASP Cornucopia Mobile App Edition v2.0",
                hasCustomTitle: true,
                path: "20260910-owasp-cornucopia-mobile-app-edition-v2",
                sourcePath: "20260910-OWASP-Cornucopia-Mobile-App-Edition-v2",
                author: "johan-sydseter",
                markdown: "# Heading",
                tags: ["owasp", "mobile", "v2.0"],
                hidden: false,
                date: "20260910",
                description: "Mobile App Edition v2.0 release.",
            },
        ]);

        const result = await load({
            params: { slug: "20260910-OWASP-Cornucopia-Mobile-App-Edition-v2" },
        } as never);

        expect(localCacheMock).toHaveBeenCalledWith(expect.any(Function), 20, "posts");
        expect(result.metadata.title).toBe(
            "OWASP Cornucopia Mobile App Edition v2.0 | OWASP Cornucopia",
        );
        expect(result.metadata.canonicalUrl).toBe(
            "https://cornucopia.owasp.org/news/20260910-owasp-cornucopia-mobile-app-edition-v2",
        );
        expect(result.metadata.keywords).toBe("owasp, mobile, v2.0");
    });

    it("formats slug fallback titles and derives excerpt/default keywords when optional fields are empty", async () => {
        vi.spyOn(controllerModule, "getBlogposts").mockReturnValue([
            {
                title: "why-play-cornucopia",
                hasCustomTitle: false,
                path: "20231210-why-play-cornucopia",
                author: "ive-verstappen",
                markdown: "# Why Play?\n\nPlay **Cornucopia** with your team!",
                tags: [],
                hidden: false,
                date: "20231210",
                description: "",
            },
        ]);

        const result = await load({
            params: { slug: "20231210-why-play-cornucopia" },
        } as never);

        expect(result.metadata.title).toBe("Why Play Cornucopia | OWASP Cornucopia");
        expect(result.metadata.description).toBe("Why Play? Play Cornucopia with your team!");
        expect(result.metadata.keywords).toBe("OWASP, Cornucopia, news, security");
    });

    it("throws 404 when the requested slug does not match any published post (including 'posts' cache-key probe)", async () => {
        vi.spyOn(controllerModule, "getBlogposts").mockReturnValue([]);

        await expect(
            load({ params: { slug: "does-not-exist" } } as never),
        ).rejects.toMatchObject({ status: 404 });

        await expect(
            load({ params: { slug: "posts" } } as never),
        ).rejects.toMatchObject({ status: 404 });
    });

    it("uses blogpost.sourcePath in +page.svelte so mixed-case post directories link to valid GitHub paths", () => {
        const svelteSource = fs.readFileSync(path.join(__dirname, "+page.svelte"), "utf8");

        expect(svelteSource).toContain("data/news/{blogpost.sourcePath ?? blogpost.path}/index.md");
    });
});
