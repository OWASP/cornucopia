import { getPageMetadata } from '$lib/utils/pageMetadata.js';
import { DeckService } from '$lib/services/deckService';
import { SuitController } from '../../domain/suit/suitController';
import { FileSystemHelper } from '$lib/filesystem/fileSystemHelper';
import { MappingService } from '$lib/services/mappingService';
import { DeckConfigService } from '$lib/services/deckConfigService';
import { getCardImagesByEdition, getSuitStylingByEdition } from '$lib/services/cardAppearanceLoader';
import type { Card } from '../../domain/card/card';

export const load = ((_event) => {
  const deckService = new DeckService();
  const lang = 'en';
  const decks = new Map<string, Map<string, unknown>>([[lang, deckService.getCards(lang)]]);
  const cardVersions = new Map<string, Map<string, Card>>();
  for (const deck of DeckConfigService.getBrowsableDecks()) {
    for (const version of deck.versions) {
      cardVersions.set(
        `${deck.edition}-${version.version}`,
        deckService.getCardDataForEditionVersionLang(deck.edition, version.version, lang)
      );
    }
  }

  const metadata = getPageMetadata('cards', 'https://cornucopia.owasp.org/cards');

  return {
    metadata,
    suits: SuitController.getSuits(),
    decks: decks,
    cardVersions,
    mappingData: (new MappingService()).getCardMappingForLatestEdtions(),
    content: FileSystemHelper.getDataFromPath('data/website/pages/cards'),
    cardImages: getCardImagesByEdition(),
    suitStyling: getSuitStylingByEdition(),
    browsableDecks: DeckConfigService.getBrowsableDecks()
  };
});
