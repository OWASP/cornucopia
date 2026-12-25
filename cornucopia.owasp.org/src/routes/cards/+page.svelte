<script lang="ts">
    import Metadata from "$lib/components/metadata.svelte";
    import SvelteMarkdown from 'svelte-markdown';
    import { renderersForGeneralUse } from '$lib/components/renderers/renderers';
    import type { PageData } from "./$types";
    import CardPreview from "$lib/components/cardPreview.svelte";
    import {Text} from "$lib/utils/text.js"
    import type { Card } from "../../domain/card/card.js";
    import { MappingController } from "../../domain/mapping/mappingController.js";
    import { readLang, readTranslation } from '$lib/stores/stores';
    import type { Suit } from "../../domain/suit/suit.js";
    import { SvelteMap } from 'svelte/reactivity';

    interface Props {
        data: PageData;
    }

    let { data }: Props = $props();
    const lang = readLang();
    let t = readTranslation();
    let content = $derived(data.content.get($lang) || data.content.get('en'));
    let decks = $derived(data?.decks);
    let cards = $derived(decks?.get($lang));
    let suits = $derived(data.suits);
    let mappingData = $derived(data.mappingData);
    let cardImages = $derived(data.cardImages);
    let suitStyling = $derived(data.suitStyling);
    let cardVersions = $derived(data.cardVersions);


    let browsableDecks = $derived(data.browsableDecks);
    let searchTerm = $state('');
    let selectedEdition = $state('all');
    let selectedVersion = $state('all');
    let selectedSuit = $state('all');

    let allSearchCards = $derived.by(() => {
        const result: Card[] = [];
        const seen = new Set<string>();

        for (const deckCards of cardVersions.values()) {
            for (const searchCard of deckCards.values()) {
                const key = `${searchCard.edition}-${searchCard.version}-${searchCard.id}`;
                if (!seen.has(key)) {
                    seen.add(key);
                    result.push(searchCard);
                }
            }
        }

        return result;
    });

    let availableVersions = $derived.by(() => {
        const editions = selectedEdition === 'all'
            ? browsableDecks
            : browsableDecks.filter((deck) => deck.edition === selectedEdition);
        return [...new Set(editions.flatMap((deck) => deck.versions.map((item) => item.version)))];
    });

    let availableSuits = $derived.by(() => {
        const suits = new Map<string, string>();
        for (const searchCard of allSearchCards) {
            if (selectedEdition !== 'all' && searchCard.edition !== selectedEdition) continue;
            if (selectedVersion !== 'all' && searchCard.version !== selectedVersion) continue;
            suits.set(searchCard.suit, searchCard.suitName);
        }
        return [...suits.entries()].sort((a, b) => a[1].localeCompare(b[1]));
    });

    let filteredSearchCards = $derived.by(() => {
        const query = searchTerm.trim().toLocaleLowerCase();
        return allSearchCards
            .filter((searchCard) => {
                if (selectedEdition !== 'all' && searchCard.edition !== selectedEdition) return false;
                if (selectedVersion !== 'all' && searchCard.version !== selectedVersion) return false;
                if (selectedSuit !== 'all' && searchCard.suit !== selectedSuit) return false;
                if (!query) return true;

                return [
                    searchCard.id,
                    searchCard.suit,
                    searchCard.suitName,
                    searchCard.name,
                    searchCard.desc,
                    searchCard.summary
                ].some((value) => value?.toLocaleLowerCase().includes(query));
            })
            .sort((a, b) => a.id.localeCompare(b.id));
    });

    let hasSearchFilters = $derived(
        searchTerm.trim() !== '' || selectedEdition !== 'all' || selectedVersion !== 'all' || selectedSuit !== 'all'
    );

    function getSuitsForEdition(edition: string): Suit[] {
        return (suits?.get(`${edition}-${$lang}`) || suits?.get(`${edition}-en`)) as Suit[];
    }

    let version : string = $state(browsableDecks[0]?.edition ?? '');
    let currentDeck = $derived(browsableDecks.find((deck) => deck.edition === version));
    let currentSuits = $derived(getSuitsForEdition(version));

    let _suit : string;
    let card : Card = $derived(cards?.get(currentDeck?.defaultPreviewCard ?? 'VE2') as Card);

    let mapping = $derived.by(() =>
        card ? (new MappingController(mappingData?.get(version))).getCardMappings(card.id) : []
    );

    let map : Map<string,boolean> = new SvelteMap();
    setTree(false);

    function setTree(expand : boolean)
    {
        // Collapse or expand the entire tree of suits
        for(let i = 0 ; i < (currentSuits?.length as number) ; i++)
        {
            if (currentSuits !== undefined && typeof currentSuits[i] !== 'undefined') map.set(currentSuits[i]?.name,expand);
        }
    }

    function toggle(suit : string)
    {
        let value : boolean = map?.get(suit) || false;
        map.set(suit,!value);
        map = map;
    }

    function changeVersion(versionParam : string)
    {
        version = versionParam;
        // Collapse the entire tree down when switching between versions
        setTree(false);
        const deck = browsableDecks.find((d) => d.edition === versionParam);
        card = cards?.get(deck?.defaultPreviewCard ?? 'VE2') as Card;
    }


    function enter(suitParam : string, cardParam : string)
    {
        _suit = suitParam;
        card = cards?.get(cardParam) as Card;
        mapping = (new MappingController(mappingData?.get(version))).getCardMappings(card.id);
    }

    function changeEdition(edition: string) {
        selectedEdition = edition;
        selectedVersion = 'all';
        selectedSuit = 'all';
    }

    function changeVersionFilter(versionParam: string) {
        selectedVersion = versionParam;
        selectedSuit = 'all';
    }
</script>
{#if data.metadata}<Metadata metadata={data.metadata} />{/if}
<div>
<section title="OWASP Cornucopia decks" id="decks">
{#if content != ''}
<SvelteMarkdown renderers={renderersForGeneralUse} source={content}></SvelteMarkdown>
{/if}
<p class="button-container script">
    {#each browsableDecks as deck (deck.edition)}
    <button title="{deck.displayName} {$t(deck.buttonLabelKey ?? '')}" class:button-selected={version == deck.edition} onclick={()=>changeVersion(deck.edition)}>{$t(deck.buttonLabelKey ?? '')}</button>
    {/each}
</p>
</section>
<div class="script">
    {#each getSuitsForEdition(browsableDecks[0]?.edition ?? '') as suit (suit.name)}
        {#each suit.cards as card (card)}
            <p><a title="{cards?.get(card)?.editionName} suit {suit.name}, card {card}" class="card hide" href={cards?.get(card)?.url ?? ''}>{suit.name} {card}</a></p>
        {/each}
    {/each}

    {#if currentDeck}
    <h2 title="{currentDeck.displayName} {$t(currentDeck.descriptionHeadingKey ?? '')}">{$t(currentDeck.descriptionHeadingKey ?? '')}</h2>
    <p class="text">
        <!-- eslint-disable-next-line svelte/no-at-html-tags -->
        {@html $t(currentDeck.descriptionBodyKey ?? '')}
    </p>
    {/if}
    <section class="search-panel" aria-label="Search and filter cards">
        <div class="search-panel-header">
            <div>
                <span class="search-eyebrow">Card browser</span>
                <h2>Find a card</h2>
            </div>
            <p>Search the decks or narrow the list by edition, version, and suit.</p>
        </div>
        <div class="search-controls">
            <label>
                Search
                <input
                    type="search"
                    placeholder="Search by card ID, suit, or text"
                    bind:value={searchTerm}
                />
            </label>
            <label>
                Edition
                <span class="select-wrap">
                    <select value={selectedEdition} onchange={(event) => changeEdition((event.currentTarget as HTMLSelectElement).value)}>
                        <option value="all">All editions</option>
                        {#each browsableDecks as deck (deck.edition)}
                            <option value={deck.edition}>{deck.displayName}</option>
                        {/each}
                    </select>
                </span>
            </label>
            <label>
                Version
                <span class="select-wrap">
                    <select value={selectedVersion} onchange={(event) => changeVersionFilter((event.currentTarget as HTMLSelectElement).value)}>
                        <option value="all">All versions</option>
                        {#each availableVersions as availableVersion (availableVersion)}
                            <option value={availableVersion}>v{availableVersion}</option>
                        {/each}
                    </select>
                </span>
            </label>
            <label>
                Suit
                <span class="select-wrap">
                    <select bind:value={selectedSuit}>
                        <option value="all">All suits</option>
                        {#each availableSuits as suit (suit[0])}
                            <option value={suit[0]}>{Text.Format(suit[1])}</option>
                        {/each}
                    </select>
                </span>
            </label>
        </div>

        {#if hasSearchFilters}
            <div class="search-results" aria-live="polite">
                <p class="results-summary"><strong>{filteredSearchCards.length}</strong> card{filteredSearchCards.length === 1 ? '' : 's'} found</p>
                {#if filteredSearchCards.length > 0}
                    <ul>
                        {#each filteredSearchCards as searchCard (`${searchCard.edition}-${searchCard.version}-${searchCard.id}`)}
                            <li>
                                <a class="result-card" href={searchCard.url}>
                                    <span class="result-card-title">
                                        <strong>{searchCard.id}</strong>
                                        <span>{Text.Format(searchCard.suitName)}</span>
                                    </span>
                                    <span class="result-card-meta">{searchCard.edition} · v{searchCard.version} · {searchCard.language}</span>
                                    <span class="result-card-arrow" aria-hidden="true">→</span>
                                </a>
                            </li>
                        {/each}
                    </ul>
                {:else}
                    <p class="empty-state">No cards match these search filters.</p>
                {/if}
            </div>
        {/if}
    </section>
    <div class="container">
        <div class="tree">
            {#each currentSuits as suit (suit.name)}
                <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
                <h3 title="{currentDeck?.displayName} {Text.Format(suit.name).toUpperCase()} suit" onkeypress={()=>toggle(suit.name)} onclick={()=>toggle(suit.name)}>&#x2514;&#9472;&#9472; {Text.Format(suit.name).toUpperCase()}</h3>
                {#if map?.get(suit.name)}
                    {#each suit.cards as card (card)}
                        <p onmouseenter={()=>{enter(suit.name, cards?.get(card)?.id)}}>
                            <a title="{cards?.get(card)?.editionName} {Text.Format(suit.name).toUpperCase()}, {cards?.get(card)?.id}" href={cards?.get(card)?.url ?? ''}>&#9500;&#9472;&#9472; {cards?.get(card)?.id}</a>
                        </p>
                    {/each}
                {/if}
            {/each}
        </div>
        <div class="preview-container">
                <CardPreview {card} {mapping} {cardImages} {suitStyling} style="preview-card-container"></CardPreview>
        </div>
    </div>
</div>
<noscript>
    {#each browsableDecks as deck (deck.edition)}
    <div class="">
        <div>
            <h2 title="{deck.displayName} {$t(deck.descriptionHeadingKey ?? '')}">{$t(deck.descriptionHeadingKey ?? '')}</h2>
            <p class="text">
                <!-- eslint-disable-next-line svelte/no-at-html-tags -->
                {@html $t(deck.descriptionBodyKey ?? '')}
            </p>
            {#each getSuitsForEdition(deck.edition) as suit (suit.name)}
                <label for="{suit.name + '-' + deck.edition}" class="suit-button"><span class="label">&#x2514;&#9472;&#9472; {Text.Format(suit.name).toUpperCase()}</span></label>
                <input type=checkbox class="suit-button" id="{suit.name + '-' + deck.edition}"/>
                <div class="card-buttons">
                {#each suit.cards as card (card)}
                    <p>
                        <a title="{cards?.get(card)?.editionName} card: {cards?.get(card)?.id} from suit: {Text.Format(suit.name).toUpperCase()}" href={cards?.get(card)?.url ?? ''}>&#9500;&#9472;&#9472; {cards?.get(card)?.id}</a>
                    </p>
                {/each}
                </div>
            {/each}
        </div>
    </div>
    {/each}
</noscript>
</div>
<style>

    .card.hide
    {
        display: none;
    }
    .card-buttons {
        display: none;
    }

    .suit-button 
    {
        appearance: none;
    }

    .suit-button:checked + .card-buttons
    {
        display: block;
        margin-bottom: 1rem;
    }

    .card-buttons a 
    {
        text-decoration: none;
    }

    .card-buttons p 
    {
        margin-block-start: 0;
        margin-block-end: 0;
    }

    .button-container
    {
        margin-top: 1rem;
        width:auto;
    }

    .search-panel
    {
        margin: 2.5rem 0 1.5rem;
        overflow: hidden;
        border: 1px solid rgba(31, 41, 55, .16);
        border-radius: .75rem;
        background: white;
        box-shadow: 0 8px 24px rgba(31, 41, 55, .12);
    }

    .search-panel-header
    {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 1.5rem;
        padding: 1.25rem 1.5rem;
        border-bottom: 3px solid #e85d04;
        background: linear-gradient(135deg, #1f2937 0%, #111827 100%);
        color: white;
    }

    .search-panel-header h2
    {
        margin: .2rem 0 0;
        color: white;
        cursor: default;
        font-size: 1.55rem;
    }

    .search-eyebrow
    {
        color: #fb923c;
        font-size: .75rem;
        font-weight: 800;
        letter-spacing: .12em;
        text-transform: uppercase;
    }

    .search-panel-header p
    {
        max-width: 24rem;
        margin: 0;
        color: #dbe4ee;
        font-size: .95rem;
        font-weight: normal;
        line-height: 1.5;
    }

    .search-controls
    {
        display: grid;
        grid-template-columns: minmax(14rem, 2fr) repeat(3, minmax(9rem, 1fr));
        gap: 1rem;
        padding: 1.25rem 1.5rem;
        background: #fff;
    }

    .search-controls label
    {
        display: flex;
        flex-direction: column;
        gap: .35rem;
        color: var(--background);
        font-size: .85rem;
        font-weight: bold;
    }

    .search-controls input,
    .search-controls select
    {
        min-height: 2.7rem;
        padding: .5rem .7rem;
        border: 1px solid #cbd5e1;
        border-radius: .4rem;
        outline: none;
        background: #f8fafc;
        color: var(--background);
        font: inherit;
        transition: border-color .2s ease, box-shadow .2s ease, background .2s ease;
    }

    .select-wrap
    {
        position: relative;
        display: block;
    }

    .select-wrap::after
    {
        position: absolute;
        top: 50%;
        right: .8rem;
        color: #e85d04;
        content: '⌄';
        font-size: 1.15rem;
        font-weight: 800;
        line-height: 1;
        pointer-events: none;
        transform: translateY(-58%);
    }

    .search-controls select
    {
        width: 100%;
        appearance: none;
        cursor: pointer;
        padding-right: 2.4rem;
    }

    .search-controls select:hover
    {
        border-color: #94a3b8;
        background: #fff;
    }

    .search-controls input::placeholder
    {
        color: #64748b;
    }

    .search-controls input:focus,
    .search-controls select:focus
    {
        border-color: #e85d04;
        background: #fff;
        box-shadow: 0 0 0 3px rgba(232, 93, 4, .18);
    }

    .search-results
    {
        padding: 1rem 1.5rem 1.5rem;
        border-top: 1px solid #e2e8f0;
        background: #f6f9fc;
    }

    .results-summary
    {
        margin: 0 0 .75rem;
        color: #475569;
        font-size: .9rem;
        font-weight: normal;
    }

    .results-summary strong { color: var(--background); }

    .search-results ul
    {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(16rem, 1fr));
        gap: .75rem;
        list-style: none;
        margin: 0;
        padding: 0;
    }

    .search-results li
    {
        min-width: 0;
    }

    .result-card
    {
        position: relative;
        display: flex;
        min-height: 5.25rem;
        flex-direction: column;
        justify-content: space-between;
        gap: .45rem;
        padding: .9rem 2.5rem .85rem 1rem;
        border: 1px solid #dbe3ec;
        border-left: 4px solid #61b6e6;
        border-radius: .5rem;
        background: white;
        color: var(--background);
        text-decoration: none;
        box-shadow: 0 2px 8px rgba(31, 41, 55, .06);
        transition: transform .2s ease, border-color .2s ease, box-shadow .2s ease;
    }

    .result-card:hover,
    .result-card:focus-visible
    {
        border-color: #e85d04;
        box-shadow: 0 6px 16px rgba(31, 41, 55, .15);
        color: var(--background);
        outline: none;
        transform: translateY(-2px);
    }

    .result-card-title
    {
        display: flex;
        align-items: baseline;
        gap: .5rem;
        padding: 0;
    }

    .result-card-title strong
    {
        color: #e85d04;
        font-size: 1.1rem;
    }

    .result-card-title > span
    {
        font-weight: 700;
    }

    .result-card-meta
    {
        padding: 0;
        color: #64748b;
        font-size: .78rem;
        font-weight: normal;
    }

    .result-card-arrow
    {
        position: absolute;
        top: 50%;
        right: 1rem;
        padding: 0;
        color: #e85d04;
        font-size: 1.5rem;
        font-weight: normal;
        transform: translateY(-50%);
    }

    .empty-state
    {
        margin: 0;
        padding: 1.5rem;
        border: 1px dashed #cbd5e1;
        border-radius: .5rem;
        color: #64748b;
        text-align: center;
    }

    
    button
    {
        font-weight: bold;
        background: none;
        border:none;
        font-size: 1.2rem;
        outline: 1px var(--background) solid;
        color: var(--background);
        background-color: white;
        padding: .5rem;
        cursor:pointer;
    }

    button:hover
    {
        opacity: 50%;
    }

    .button-selected
    {
        outline: 1px var(--background) solid;
        background-color: var(--background);
        color: var(--background);    
        color:white;
    }

    .preview-container
    {
        padding-left: 1rem;
        width : 40%;
        min-width: 45%;
    }

    .container
    {
        display: flex;
        flex-direction: row;
        width : 100%;
        height : 100%;
        margin-bottom: 50vh;
    }
    .text
    {
        font-size: 1.2rem;
        font-family: var(--font-body);
        font-weight: normal;
    }

    h2,h3,.label
    {
        margin:0;
        cursor:pointer;
    }

    h3:hover,.label
    {
        opacity: 50%;
    }

    .tree
    {
        width : 50%;
    }

    p,a,h2,h3,.label {
        font-weight: bold;
    }

    .tree p:hover
    {
        background-color: rgba(255,255,255,.1);
    }

    .tree p
    {
        margin:0;
        padding : 0rem;
        margin-left: 3rem;
        width : 100%;
    }


    .tree a
    {
        text-decoration: none;
        color:black;
    }

    a:hover
    {
        opacity: 50%;
    }

    @media (max-width: 767px) 
    {
        .search-panel-header
        {
            align-items: flex-start;
            flex-direction: column;
            gap: .75rem;
            margin: 0;
        }

        .search-panel-header,
        .search-controls,
        .search-results
        {
            margin-left: 0;
            margin-right: 0;
        }

        .search-controls
        {
            grid-template-columns: 1fr;
        }

        .tree
        {
            width : 100%;
        }

        .preview-container
        {
            display: none;
        }

        button
        {
            width: 90%;
        }

        div
        {
            margin: 0rem 1rem;
        }
    }
</style>




