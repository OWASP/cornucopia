<script lang="ts">
    import { page } from '$app/state';
    import { resolve } from '$app/paths';
    import { readTranslation } from '$lib/stores/stores';
    import TextImage from '$lib/components/textImage.svelte';

    const t = readTranslation();

    function goBack(event: MouseEvent) {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
        const canGoBack = window.navigation?.canGoBack ?? history.length > 1;
        if (!canGoBack) return;

        event.preventDefault();
        history.back();
    }
</script>

<div class="error-message">
    <TextImage title="OWASP Cornucopia - In devs we trust" src="/images/cornucopia_logo_in_devs_we_trust.svg" align="left">
        <h2>Request failed. Even Cornucopia can't cope with infinity ∞</h2>
        <p>Status: {page.status}</p>
        <p>Message: {page.error?.message}</p>
        <div class="actions" data-sveltekit-reload>
            <a href={resolve('/')} onclick={goBack}>
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 12H4m7-7-7 7 7 7"/></svg>
                {$t('layout.goBack')}
            </a>
            <a href={resolve('/')}>
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 10 12 3l9 7v11h-7v-7h-4v7H3Z"/></svg>
                {$t('layout.home')}
            </a>
        </div>
    </TextImage>
</div>

<style>
    .error-message
    {
        min-height: 80vh;
    }

    .actions {
        display: flex;
        flex-wrap: wrap;
        gap: 0.75rem;
        margin-top: 1.5rem;
    }

    .actions a {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 0.5rem;
        min-width: 8rem;
        min-height: 44px;
        box-sizing: border-box;
        padding: 0.75rem 1rem;
        border: 0;
        border-radius: 0.5rem;
        background: var(--background);
        color: white;
        font: inherit;
        font-weight: 600;
        text-decoration: none;
        cursor: pointer;
    }

    .actions a:hover,
    .actions a:focus-visible {
        background: var(--accent);
        color: var(--background);
    }

    svg {
        width: 1.125rem;
        height: 1.125rem;
        fill: none;
        stroke: currentColor;
        stroke-width: 2;
        stroke-linejoin: round;
        stroke-linecap: round;
    }
</style>
