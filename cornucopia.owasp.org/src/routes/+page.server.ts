import { getPageMetadata } from '#lib/utils/pageMetadata.js';
import { DeckService } from "#lib/services/deckService.ts";
import { MappingService } from "#lib/services/mappingService.ts";
import { SuitController } from "../domain/suit/suitController";

export function load(_event)
{
    const metadata = getPageMetadata('home', 'https://cornucopia.owasp.org');

    return {
        metadata,
        suits: SuitController.getSuits(),
        cards: (new DeckService()).getCards('en'),
        mappingData: (new MappingService()).getCardMappingForLatestEdtions()
    }
}
