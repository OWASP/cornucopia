import { error } from "@sveltejs/kit";
import { LocalCache } from "$lib/utils/cache.js";
import { formatBlogpostTitle, type Blogpost } from "../../../domain/blogpost/blogpost.js";
import { getBlogposts } from "../../../domain/blogpost/blogpostController.js";
import { Text } from "$lib/utils/text.js";
import type { PageMetadata } from "$lib/types/metadata.js";

export async function load({ params })
{
    const slug: string = params.slug.trim().toLowerCase();
    const posts: Blogpost[] = await LocalCache(() => getBlogposts(), 20, "posts");
    const blogpost = Array.isArray(posts)
        ? posts.find((post) => post.path === slug)
        : undefined;

    if (!blogpost || !blogpost.path) {
        error(404, `News article not found: ${params.slug}`);
    }

    const canonicalUrl = `https://cornucopia.owasp.org/news/${encodeURIComponent(blogpost.path)}`;

    // Use front-matter description; fall back to body excerpt only when absent
    const excerpt = (blogpost.markdown || '')
        .replace(/[#*_>`]/g, '')
        .replace(/\n+/g, ' ')
        .trim()
        .slice(0, 160);

    const description = blogpost.description || excerpt || 'OWASP Cornucopia news article.';

    // Preserve explicit front-matter title verbatim; format slug/description fallback
    const displayTitle = blogpost.title
        ? formatBlogpostTitle(blogpost)
        : Text.Format(blogpost.description || blogpost.path);
    const title = `${displayTitle} | OWASP Cornucopia`;

    // Normalize tags from front-matter
    const keywords = Array.isArray(blogpost.tags) && blogpost.tags.length > 0
        ? blogpost.tags.map((t: string) => t.trim()).filter(Boolean).join(', ')
        : 'OWASP, Cornucopia, news, security';

    const metadata: PageMetadata = {
        title,
        description,
        keywords,
        canonicalUrl,
        type: 'article',
    };

    return { metadata, blogpost };
}
