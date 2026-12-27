import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import fs from "fs";
import { FileSystemHelper } from "$lib/filesystem/fileSystemHelper";

vi.mock("$lib/utils/cache", () => ({
    LocalCacheSync: vi.fn((fn: () => unknown) => fn()),
}));

import { formatBlogpostTitle } from "./blogpost";
import {
    getBlogposts,
    getBlogpostsByAuthor,
    getBlogpostByTitle,
} from "./blogpostController";

describe("blogpostController", () => {
    beforeEach(() => {
        vi.restoreAllMocks();
    });

    afterEach(() => {
        vi.restoreAllMocks();
    });

    it("preserves explicit front-matter titles, reads mixed-case folders without lowercasing filepath, and normalizes tags", () => {
        vi.spyOn(FileSystemHelper, "getDirectories").mockReturnValue([
            "20260910-OWASP-Cornucopia-Mobile-v2",
            "20240314-implement-owasp-top10",
            "20260801-array-tags",
        ]);

        vi.spyOn(fs, "readFileSync").mockImplementation((filepath) => {
            const p = String(filepath);
            if (p === "./data/news/20260910-OWASP-Cornucopia-Mobile-v2/index.md") {
                return `---
date: 20260910
author: johan-sydseter
tags: owasp, cornucopia, owasp, v2.0
hidden: false
title: OWASP Cornucopia Mobile App Edition v2.0
description: Release announcement
---
Body 1`;
            }
            if (p === "./data/news/20240314-implement-owasp-top10/index.md") {
                return `---
date: "20240314"
author: ive-verstappen
tags: owasp-top10, Agile, 
hidden: false
description: Top 10 post
---
Body 2`;
            }
            if (p === "./data/news/20260801-array-tags/index.md") {
                return `---
date: 20260801
author: johan-sydseter
title: "  OWASP Cornucopia  "
tags:
  - gsoc
  - 2026
  - ""
hidden: false
---
Body 3`;
            }
            throw new Error(`Unexpected path (lowercased before read?): ${p}`);
        });

        const posts = getBlogposts(new Date(2026, 11, 27));
        expect(posts).toHaveLength(3);
        expect(posts.map((p) => p.date)).toEqual(["20260910", "20260801", "20240314"]);

        const customTitled = posts[0];
        expect(customTitled.path).toBe("20260910-owasp-cornucopia-mobile-v2");
        expect(customTitled.sourcePath).toBe("20260910-OWASP-Cornucopia-Mobile-v2");
        expect(customTitled.title).toBe("OWASP Cornucopia Mobile App Edition v2.0");
        expect(customTitled.hasCustomTitle).toBe(true);
        expect(formatBlogpostTitle(customTitled)).toBe("OWASP Cornucopia Mobile App Edition v2.0");
        expect(customTitled.tags).toEqual(["owasp", "cornucopia", "v2.0"]);

        const slugTitled = posts[2];
        expect(slugTitled.title).toBe("implement-owasp-top10");
        expect(slugTitled.hasCustomTitle).toBe(false);
        expect(formatBlogpostTitle(slugTitled)).toBe("Implement Owasp Top10");
        expect(slugTitled.tags).toEqual(["owasp-top10", "Agile"]);

        const arrayTagged = posts[1];
        expect(arrayTagged.title).toBe("  OWASP Cornucopia  ");
        expect(formatBlogpostTitle(arrayTagged)).toBe("  OWASP Cornucopia  ");
        expect(arrayTagged.tags).toEqual(["gsoc", "2026"]);
        expect(arrayTagged.description).toBe("");
    });

    it("skips hidden, future-dated, and invalid-date posts and handles missing attributes safely", () => {
        vi.spyOn(FileSystemHelper, "getDirectories").mockReturnValue([
            "20231201-hidden-post",
            "20270115-future-post",
            "20240101-missing-date",
            "customslug",
        ]);

        vi.spyOn(fs, "readFileSync").mockImplementation((filepath) => {
            const p = String(filepath);
            if (p.includes("hidden-post")) {
                return `---\ndate: 20231201\nhidden: true\n---\nHidden`;
            }
            if (p.includes("future-post")) {
                return `---\ndate: 20270115\nhidden: false\n---\nFuture`;
            }
            if (p.includes("missing-date")) {
                return `---\nhidden: false\n---\nNo date`;
            }
            return `---\ndate: 20240501\n---\nMinimal post`;
        });

        const posts = getBlogposts(new Date(2026, 11, 27));
        expect(posts).toHaveLength(1);
        expect(posts[0].path).toBe("customslug");
        expect(posts[0].title).toBe("customslug");
        expect(posts[0].author).toBe("");
        expect(posts[0].tags).toEqual([]);
    });

    it("filters by author and looks up posts case-insensitively by slug", () => {
        vi.spyOn(FileSystemHelper, "getDirectories").mockReturnValue([
            "20260910-owasp-mobile",
            "20240201-other-post",
        ]);
        vi.spyOn(fs, "readFileSync").mockImplementation((filepath) => {
            if (String(filepath).includes("owasp-mobile")) {
                return `---\ndate: 20260910\nauthor: johan-sydseter\n---\nMobile`;
            }
            return `---\ndate: 20240201\nauthor: ive-verstappen\n---\nOther`;
        });

        expect(getBlogpostsByAuthor("johan-sydseter")).toHaveLength(1);
        expect(getBlogpostByTitle("  20260910-OWASP-MOBILE  ").path).toBe("20260910-owasp-mobile");
        expect(getBlogpostByTitle("does-not-exist")).toEqual({});
    });
});
