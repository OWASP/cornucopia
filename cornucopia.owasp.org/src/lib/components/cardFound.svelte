<script lang="ts">
  import { Text } from "$lib/utils/text";
  import Explanation from "./explanation.svelte";
  import CardBrowser from "$lib/components/cardBrowser.svelte";
  import type { Card } from "$domain/card/card";
  import ViewSourceOnGithub from "$lib/components/viewSourceOnGithub.svelte";
  import type { Route } from "$domain/routes/route";
  import { MappingController } from "$domain/mapping/mappingController";
  import Taxonomy from "./Taxonomy.svelte";
  import LanguagePicker from "$lib/components/languagePicker.svelte";
  import type { LanguagesByVersion } from "$lib/components/languagePickerUrl";
  import { readTranslation } from "$lib/stores/stores";
  import Concept from './concept.svelte';
  import type { CardImage } from "$lib/services/cardImagesService";
  import type { SuitStyling } from "$lib/services/suitStylingService";

  interface Props {
    mappingData: any;
    card: Card;
    cards: Map<string, Card>;
    routes: Map<string, Route[]>;
    languages: string[];
    language: string;
    capecData?: any;
    versions: string[];
    languagesByVersion?: LanguagesByVersion;
    cardImages?: Record<string, Record<string, CardImage>>;
    suitStyling?: Record<string, Record<string, SuitStyling>>;
    asvsVersion?: string;
    howToPlayLink: string;
  }

  let {
    mappingData,
    card = $bindable(),
    cards,
    routes,
    languages,
    versions,
    languagesByVersion = undefined,
    language,
    capecData = undefined,
    cardImages = undefined,
    suitStyling = undefined,
    asvsVersion,
    howToPlayLink
  }: Props = $props();
    
  const controller = $derived(new MappingController(mappingData));
  let t = readTranslation();
  let mappings = $derived(controller.getCardMappings(card.id));
  let copied = $state(false);
  let copyTimeout: ReturnType<typeof setTimeout> | undefined;

  async function copyCardLink() {
    const cardPath = card.url || `/cards/${card.id}`;
    const url = new URL(cardPath, window.location.origin).href;

    try {
      if (navigator.clipboard) {
        await navigator.clipboard.writeText(url);
      } else {
        const el = document.createElement('textarea');
        el.value = url;
        el.setAttribute('readonly', '');
        el.style.position = 'absolute';
        el.style.left = '-9999px';
        document.body.appendChild(el);
        el.select();
        document.execCommand('copy');
        document.body.removeChild(el);
      }

      copied = true;
      if (copyTimeout) clearTimeout(copyTimeout);
      copyTimeout = setTimeout(() => {
        copied = false;
      }, 2000);
    } catch {
      copied = false;
    }
  }

</script>
<LanguagePicker 
  edition={card.edition}
  cardId={card.id}
  version={card.version}
  currentLanguage={language}
  {languages}
  {versions}
  {languagesByVersion}
/>
<div>
  <h1 title="OWASP Cornucopia card {Text.convertToTitleCase(card.suitName)} ({card.id})" class="title">{Text.convertToTitleCase(card.suitName)} ({card.id})</h1>
  <CardBrowser {card} {cards} mappingData={mappings} {cardImages} {suitStyling}></CardBrowser>
  <button
    class="copy-link-btn"
    onclick={copyCardLink}
    aria-live="polite"
  >
    {copied ? '✓ Copied!' : `🔗 ${$t('cards.cardFound.copy')}`}
  </button>
  <a title="How to play OWASP Cornucopia" class="link" href={howToPlayLink}>{$t('cards.cardFound.a')}</a>
  <Concept card={card}></Concept>
  <Explanation card={card}></Explanation>
  <Taxonomy
    {card}
    {mappingData}
    {routes}
    {capecData}
    {asvsVersion}
  />
    {#key card}
        <ViewSourceOnGithub path={card.githubUrl}></ViewSourceOnGithub>
    {/key}
</div>

<style>
  p {
    font-size: 1.5rem;
  }
  h1,
  a,
  p {
    color: var(--background);
    font-family: var(--font-title);
    font-weight: 400;
  }

  .link {
    text-align: center;
    width: 100%;
    display: block;
    margin-top: 1rem;
    margin-bottom: 1rem;
    font-size: 1.5rem;
  }

  .title {
    background: var(--background);
    color: white;
    padding: 0.5rem;
    text-transform: uppercase;
  }

  .copy-link-btn {
    display: block;
    margin: 0.5rem auto;
    padding: 0.5rem 1.5rem;
    background: none;
    border: 2px solid var(--background);
    color: var(--background);
    font-family: var(--font-title);
    font-size: 1rem;
    cursor: pointer;
    border-radius: 4px;
    transition: var(--transition);
  }
  .copy-link-btn:hover {
    background: var(--background);
    color: white;
  }
  .clicable {
    cursor: pointer;
  }
</style>
