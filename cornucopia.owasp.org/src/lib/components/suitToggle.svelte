<script lang="ts">
    import {Text} from "$lib/utils/text.js"

    interface Props {
        name: string;
        deckName?: string;
        expanded: boolean;
        ontoggle: () => void;
    }

    let { name, deckName = 'OWASP Cornucopia', expanded, ontoggle }: Props = $props();
    let label = $derived(Text.Format(name).toUpperCase());
</script>

<h3 title="{deckName} {label} suit">
    <button type="button" aria-expanded={expanded} onclick={ontoggle}><span aria-hidden="true">&#x2514;&#9472;&#9472;</span> {label}</button>
</h3>

<style>
    h3
    {
        margin: 0;
        font-weight: bold;
    }

    h3:hover
    {
        opacity: 50%;
    }

    button
    {
        width: 100%;
        padding: 0;
        border: none;
        background: none;
        color: inherit;
        font: inherit;
        text-align: left;
        cursor: pointer;
    }

    button:focus-visible
    {
        outline: 2px var(--background) solid;
    }
</style>
