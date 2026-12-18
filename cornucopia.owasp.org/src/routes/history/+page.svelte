<script>
    import SvelteMarkdown from 'svelte-markdown'
    import { renderers } from '#lib/components/renderers/renderers.ts';
    import {readLang, readTranslation} from "#lib/stores/stores.ts";

    /** @type {{data: any}} */
    let { data } = $props();
    let t = readTranslation();
    const lang = readLang();
    let content = $derived(data.content.get($lang) || data.content.get('en'));
</script>
<svelte:head>
    <title>{$t('history.head.title')}</title>
    <link rel="canonical" href="https://cornucopia.owasp.org/history" />
    <meta name="description" content="{$t('history.head.description')}" />
	<meta name="keywords" content="{$t('history.head.keywords')}" />
    <meta property="og:title" content="{$t('history.head.title')}">
    <meta property="og:description" content="{$t('history.head.description')}">
    <meta name="twitter:title" content="{$t('history.head.title')}">
    <meta name="twitter:description" content="{$t('history.head.description')}">
</svelte:head>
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
            margin : 0rem 1rem;
        }

    }
</style>
