<script lang="ts">
    import { resolve } from "$app/paths";
    import { getAttackHref, type Attack } from "$lib/cardAttacks";
    import { readTranslation } from "$lib/stores/stores";

    interface Props {
        attacks: Attack[];
    }

    let { attacks }: Props = $props();
    let t = readTranslation();
</script>

{#each attacks as attack (attack.url)}
    <p>
        <a
            title={attack.name}
            href={resolve(getAttackHref(attack.url))}
        >
            {attack.name}
        </a>
    </p>
{:else}
    <p>{$t('cards.mappings.no_attacks')}</p>
{/each}

<style>
    p {
        font-size: 1.5rem;
    }

    a,
    p {
        color: var(--background);
        font-family: var(--font-title);
        font-weight: 400;
    }
</style>
