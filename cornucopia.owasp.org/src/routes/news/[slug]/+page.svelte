<script>
    import Metadata from "$lib/components/metadata.svelte";
    import SvelteMarkdown from "svelte-markdown";
    import { newsRenderers } from "$lib/components/renderers/renderers";
    import BlogpostMetadata from "$lib/components/blogpostMetadata.svelte";
    import { readTranslation } from "$lib/stores/stores";
    let t = readTranslation();
    /** @type {{data: any}} */
    let { data } = $props();
    let blogpost = $derived(data.blogpost);
    let markdownRenderers = /** @type {any} */ (newsRenderers);
</script>
{#if data.metadata}<Metadata metadata={data.metadata} />{/if}
<div>
    <BlogpostMetadata {blogpost}></BlogpostMetadata>
    <SvelteMarkdown renderers={markdownRenderers} source={blogpost.markdown}></SvelteMarkdown>
    <p>
        <a title="OWASP Cornucopia's repository" rel="noopener" href="https://github.com/OWASP/cornucopia/tree/master/cornucopia.owasp.org/data/news/{blogpost.sourcePath ?? blogpost.path}/index.md">{$t("news.slug.p1")}</a>
    </p>
</div>
<style>
    p {
        text-align: center;
    }
    @media (max-width: 767px) {
        div {
            margin: 0rem 1rem;
        }
    }
</style>