<script>
    import Metadata from "#lib/components/metadata.svelte";
    import SvelteMarkdown from 'svelte-markdown'
    import CardVendor from '../../lib/components/cardVendor.svelte';
    import { renderers }  from '#lib/components/renderers/renderers.ts';
    import {readLang} from "#lib/stores/stores.ts";
    /** @type {{data: any}} */
    let { data } = $props();
    const lang = readLang();
    let content = $derived(data.content.get($lang) || data.content.get('en'));
</script>
{#if data.metadata}<Metadata metadata={data.metadata} />{/if}
<div>
{#if content != ''}
    <SvelteMarkdown {renderers} source={content}></SvelteMarkdown>
{/if}
<div class="vendor-container">
    <CardVendor
    vendorName="CyberSec Games"
    logoSource="/images/cybersecgames.svg"
    productImageSource="/images/owasp-cornucopia-preview.png"
    webshopLink="https://cybersecgames.com/pages/owasp-cornucopia-threat-modeling-collection">
    </CardVendor>

    <CardVendor
    vendorName="dotNET lab"
    logoSource="/images/logo-dotNET-lab.png"
    productImageSource="/images/dotNET-lab-preview.png"
    webshopLink="https://webshop.dotnetlab.eu/product/cornucopia-card-deck/">
    </CardVendor>
</div>
</div>
<style>
    .vendor-container
    {
        display:flex;
        justify-content: space-between;
        overflow: none;
    }
    @media (max-width: 767px)
    {
        
        .vendor-container {
            flex-direction: column;
            margin: auto;
            margin-top: 2rem;
            font-size: 1.2rem;
        }
        div
        {
            margin: 0rem 1rem;
        }
    }

</style>
