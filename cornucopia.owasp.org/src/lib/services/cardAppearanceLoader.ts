import { DeckService } from '#lib/services/deckService.ts';
import { CardImagesService } from '#lib/services/cardImagesService.ts';
import { SuitStylingService } from '#lib/services/suitStylingService.ts';
import type { CardImage } from '#lib/services/cardImagesService.ts';
import type { SuitStyling } from '#lib/services/suitStylingService.ts';

// Used edition as a key so future decks can add their own yaml.
export function getCardImagesByEdition(): Record<string, Record<string, CardImage>> {
    const service = new CardImagesService();
    const result: Record<string, Record<string, CardImage>> = {};
    for (const edition of DeckService.getLatestEditions()) {
        const images = service.getCardImages(edition, DeckService.getLatestVersion(edition));
        if (images) result[edition] = images;
    }
    return result;
}

export function getSuitStylingByEdition(): Record<string, Record<string, SuitStyling>> {
    const service = new SuitStylingService();
    const result: Record<string, Record<string, SuitStyling>> = {};
    for (const edition of DeckService.getLatestEditions()) {
        const styling = service.getSuitStyling(edition, DeckService.getLatestVersion(edition));
        if (styling) result[edition] = styling;
    }
    return result;
}
