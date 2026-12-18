<script>
    import Metadata from "#lib/components/metadata.svelte";
    import SvelteMarkdown from 'svelte-markdown';
    import { renderers }  from '#lib/components/renderers/renderers.ts';
    import {readLang} from "#lib/stores/stores.ts";

    export let data;
    const lang = readLang();
    let content = data.content.get($lang) || data.content.get('en');
</script>
{#if data.metadata}<Metadata metadata={data.metadata} />{/if}
<div>
{#if content != ''}
<SvelteMarkdown {renderers} source={content}></SvelteMarkdown>
{/if}
</div>
<style>
    @media (max-width: 767px)
    {
        div
        {
            margin: 0rem 1rem;
        }
    }
</style>
