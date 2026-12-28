<script lang="ts">
    import { page } from "$app/stores";
    import { resolve } from "$app/paths";
    import {
        generateBreadcrumbHref,
        generateBreadcrumbName,
        isCardCodeCrumb,
        parseBreadcrumbParts,
    } from "./breadcrumbs";

    let parts = $derived(parseBreadcrumbParts($page.url.pathname));
</script>

{#if parts.length > 1 && $page.status < 400 }
    <p id="breadcrumbs">
        {#each parts as part,index (index)}
            {#if index != 0}
                <span>&gt; </span>
            {/if}

            {#if isCardCodeCrumb(parts, index)}
                <a
                    title="OWASP Cornucopia: {generateBreadcrumbName(part, index)}"
                    class="card-code"
                    href={resolve(generateBreadcrumbHref(parts, index))}
                >
                    {generateBreadcrumbName(part, index)}
                </a>
            {:else}
                <a
                    title="OWASP Cornucopia: {generateBreadcrumbName(part, index)}"
                    href={resolve(generateBreadcrumbHref(parts, index))}
                >
                    {generateBreadcrumbName(part, index)}
                </a>
            {/if}
            <span> </span>
        {/each}
    </p>
{/if}

<style>
    p
    {
        padding-top: 5.5rem;
        font-size: 1.5rem;
        font-weight: bold;
        text-decoration: none;
        margin:0;
    }

    a:hover
    {
        opacity: 50%;
    }

    a
    {
        text-decoration: none;
        color:var(--background);
        transition: var(--transition);
    }

    .card-code 
    {
        text-transform: uppercase;
    }
    @media (max-width: 767px)
    {
        #breadcrumbs
        {
            margin: 0rem 1rem;
        }
    }
</style>
