import { FileSystemHelper } from "$lib/filesystem/fileSystemHelper";
import fs from "fs";
import fm from "front-matter";
import type { Blogpost } from "./blogpost";
import { LocalCacheSync } from "$lib/utils/cache";

interface BlogpostAttributes {
    title?: unknown;
    author?: unknown;
    hidden?: unknown;
    date?: unknown;
    tags?: unknown;
    description?: unknown;
}

function parseTags(rawTags: unknown): string[] {
    const items = Array.isArray(rawTags)
        ? rawTags
        : typeof rawTags === "string"
          ? rawTags.split(",")
          : [];

    const seen = new Set<string>();
    const normalized: string[] = [];

    for (const item of items) {
        if (typeof item !== "string" && typeof item !== "number") continue;
        const trimmed = String(item).trim();
        if (!trimmed || seen.has(trimmed)) continue;
        seen.add(trimmed);
        normalized.push(trimmed);
    }

    return normalized;
}

function formatDateKey(now: Date): string {
    const year = String(now.getFullYear());
    const month = String(now.getMonth() + 1).padStart(2, "0");
    const day = String(now.getDate()).padStart(2, "0");
    return `${year}${month}${day}`;
}

function normalizePostDate(rawDate: unknown): string {
    if (typeof rawDate === "number" && Number.isFinite(rawDate)) {
        return String(Math.trunc(rawDate));
    }
    if (typeof rawDate === "string") {
        return rawDate.trim();
    }
    return "";
}

export function getBlogposts(now: Date = new Date()): Blogpost[] {
    const result: Blogpost[] = [];
    const basepath = "./data/news";
    const directories = FileSystemHelper.getDirectories(basepath);
    const todayAsString = formatDateKey(now);

    for (const rawDirectory of directories) {
        const normalizedSlug = rawDirectory.toLowerCase();
        const filepath = `${basepath}/${rawDirectory}/index.md`;
        const file = fs.readFileSync(filepath, "utf8");
        const parsed = fm<BlogpostAttributes>(file);
        const attrs = parsed.attributes ?? {};

        const customTitle =
            typeof attrs.title === "string" && attrs.title.trim()
                ? attrs.title
                : undefined;
        const slugTitle = normalizedSlug.replace(/^\d{8}-/, "") || normalizedSlug;
        const date = normalizePostDate(attrs.date);
        const hidden = attrs.hidden === true || attrs.hidden === "true";

        const post: Blogpost = {
            title: customTitle ?? slugTitle,
            hasCustomTitle: customTitle !== undefined,
            markdown: parsed.body,
            author: typeof attrs.author === "string" ? attrs.author.trim() : "",
            hidden,
            date,
            tags: parseTags(attrs.tags),
            path: normalizedSlug,
            sourcePath: rawDirectory,
            description: typeof attrs.description === "string" ? attrs.description : "",
        };

        if (post.hidden) {
            continue;
        }

        if (!/^\d{8}$/.test(post.date) || post.date.localeCompare(todayAsString) > 0) {
            continue;
        }

        result.push(post);
    }

    result.sort((a: Blogpost, b: Blogpost) => b.date.localeCompare(a.date));
    return result;
}

export function getBlogpostsByAuthor(name: string): Blogpost[] {
    const blogposts: Blogpost[] = LocalCacheSync(getBlogposts, 20, "posts");
    return blogposts.filter((post) => post.author === name);
}

export function getBlogpostByTitle(title: string): Blogpost {
    const normalizedTitle = title.trim().toLowerCase();
    const blogposts: Blogpost[] = LocalCacheSync(getBlogposts, 20, "posts");
    return blogposts.find((post) => post.path === normalizedTitle) || ({} as Blogpost);
}
