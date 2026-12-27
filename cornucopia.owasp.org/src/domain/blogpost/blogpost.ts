import { Text } from "$lib/utils/text.js";

export type Blogpost = {
    title: string;
    hasCustomTitle?: boolean;
    path: string;
    sourcePath?: string;
    author: string;
    markdown: string;
    tags: string[];
    hidden: boolean;
    date: string;
    description: string;
};

export function formatBlogpostTitle(
    post: Pick<Blogpost, "title" | "hasCustomTitle">,
): string {
    if (post.hasCustomTitle) {
        return post.title;
    }
    return Text.Format(post.title);
}
