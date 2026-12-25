<script lang="ts">
    export interface FilterOption {
        value: string;
        label: string;
    }

    interface Props {
        label: string;
        value: string;
        options: FilterOption[];
        onchange: (value: string) => void;
    }

    let { label, value, options, onchange }: Props = $props();
    let open = $state(false);
    let container: HTMLDivElement;
    let selectedLabel = $derived(options.find((option) => option.value === value)?.label ?? value);

    function toggle(event: MouseEvent) {
        event.stopPropagation();
        if (!open) window.dispatchEvent(new CustomEvent('filter-dropdown-open', { detail: container }));
        open = !open;
    }

    function selectOption(option: FilterOption) {
        onchange(option.value);
        open = false;
    }

    function handleWindowClick(event: MouseEvent) {
        if (open && container && !event.composedPath().includes(container)) open = false;
    }

    function handleKeydown(event: KeyboardEvent) {
        if (event.key === 'Escape') open = false;
    }

    function handleDropdownOpen(event: Event) {
        if ((event as CustomEvent<HTMLDivElement>).detail !== container) open = false;
    }

    $effect(() => {
        window.addEventListener('filter-dropdown-open', handleDropdownOpen);
        return () => window.removeEventListener('filter-dropdown-open', handleDropdownOpen);
    });
</script>

<svelte:window onclick={handleWindowClick} onkeydown={handleKeydown} />

<div class:open class="filter-dropdown" bind:this={container}>
    <span class="filter-label">{label}</span>
    <button
        class="dropdown-trigger"
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        onclick={toggle}
    >
        <span>{selectedLabel}</span>
        <span class="dropdown-chevron" aria-hidden="true">⌄</span>
    </button>

    {#if open}
        <div class="dropdown-menu" role="listbox" aria-label={label}>
            {#each options as option (option.value)}
                <button
                    class:selected={option.value === value}
                    type="button"
                    role="option"
                    aria-selected={option.value === value}
                    onclick={() => selectOption(option)}
                >
                    <span>{option.label}</span>
                    {#if option.value === value}<span class="checkmark" aria-hidden="true">✓</span>{/if}
                </button>
            {/each}
        </div>
    {/if}
</div>

<style>
    .filter-dropdown
    {
        position: relative;
        display: flex;
        min-width: 0;
        flex-direction: column;
        gap: .35rem;
    }

    .filter-dropdown.open
    {
        z-index: 10;
    }

    .filter-label
    {
        color: var(--background);
        font-size: .85rem;
        font-weight: bold;
    }

    .dropdown-trigger
    {
        display: flex;
        width: 100%;
        min-height: 2.7rem;
        align-items: center;
        justify-content: space-between;
        gap: .75rem;
        padding: .5rem .7rem;
        border: 1px solid #cbd5e1;
        border-radius: .4rem;
        background: #f8fafc;
        color: var(--background);
        cursor: pointer;
        font: inherit;
        font-weight: 600;
        text-align: left;
        transition: border-color .2s ease, box-shadow .2s ease, background .2s ease;
    }

    .dropdown-trigger:hover,
    .dropdown-trigger[aria-expanded="true"]
    {
        border-color: #e85d04;
        background: white;
    }

    .dropdown-trigger:focus-visible
    {
        border-color: #e85d04;
        outline: none;
        box-shadow: 0 0 0 3px rgba(232, 93, 4, .18);
    }

    .dropdown-chevron
    {
        color: #e85d04;
        font-size: 1.15rem;
        font-weight: 800;
        line-height: 1;
    }

    .dropdown-menu
    {
        position: absolute;
        z-index: 100;
        top: calc(100% + .4rem);
        right: 0;
        left: 0;
        max-height: min(22rem, calc(100vh - 8rem));
        overflow: hidden;
        overflow-y: auto;
        padding: .35rem;
        border: 1px solid #334155;
        border-radius: .5rem;
        background: #1f2937;
        box-shadow: 0 12px 24px rgba(15, 23, 42, .25);
        scrollbar-color: #94a3b8 #1f2937;
        scrollbar-width: thin;
    }

    .dropdown-menu button
    {
        display: flex;
        width: 100%;
        align-items: center;
        justify-content: space-between;
        gap: .75rem;
        padding: .6rem .7rem;
        border: 0;
        border-radius: .3rem;
        background: transparent;
        color: #e5e7eb;
        cursor: pointer;
        font: inherit;
        text-align: left;
        transition: background .15s ease, color .15s ease;
    }

    .dropdown-menu button:hover,
    .dropdown-menu button:focus-visible,
    .dropdown-menu button.selected
    {
        outline: none;
        background: #e85d04;
        color: white;
    }

    .checkmark
    {
        color: #fed7aa;
        font-weight: 800;
    }

    @media (max-width: 767px)
    {
        .dropdown-menu
        {
            position: static;
            margin-top: .4rem;
        }
    }
</style>
