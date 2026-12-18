import { getPageMetadata } from '#lib/utils/pageMetadata.js';
import { DeckService } from '#lib/services/deckService.ts';
import { SuitController } from '../../domain/suit/suitController';
import { FileSystemHelper } from '#lib/filesystem/fileSystemHelper.ts';
import { MappingService } from '#lib/services/mappingService.ts';
import { DeckConfigService } from '#lib/services/deckConfigService.ts';
import { getCardImagesByEdition, getSuitStylingByEdition } from '#lib/services/cardAppearanceLoader.ts';

export const load = ((_event) => {
  const deckService = new DeckService();
  const lang = 'en';
  const decks = new Map<string, Map<string, unknown>>([[lang, deckService.getCards(lang)]]);

  const metadata = getPageMetadata('cards', 'https://cornucopia.owasp.org/cards');

  return {
    metadata,
    suits: SuitController.getSuits(),
    decks: decks,
    mappingData: (new MappingService()).getCardMappingForLatestEdtions(),
    content: FileSystemHelper.getDataFromPath('data/website/pages/cards'),
    cardImages: getCardImagesByEdition(),
    suitStyling: getSuitStylingByEdition(),
    browsableDecks: DeckConfigService.getBrowsableDecks()
  };
});
