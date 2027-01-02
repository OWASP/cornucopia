import { FileSystemHelper } from "$lib/filesystem/fileSystemHelper";
import { DeckService } from "$lib/services/deckService";
import { error } from '@sveltejs/kit';
import type { Route } from "$domain/routes/route";
import { MappingService } from "$lib/services/mappingService";
import { CapecService } from "$lib/services/capecService";
import { DeckConfigService } from "$lib/services/deckConfigService";
import { getCardImagesByEdition, getSuitStylingByEdition } from "$lib/services/cardAppearanceLoader";
import { buildVersionLanguages } from "$lib/components/languagePickerUrl";
import { Text } from "$lib/utils/text.js";
import type { PageMetadata } from "$lib/types/metadata.js";

export const load = (({ params }) => {
    const edition = params?.edition;
    const version = params?.version;
    if (!DeckService.hasBrowsableEdition(edition)) error(
      404, 'Edition not found. Only: ' + DeckService.getBrowsableEditions().join(', ') + ' are supported.');
    if (!DeckService.hasVersion(edition, version)) error(
      404, "Version not found for " + edition + ". Only: " + DeckService.getVersions(edition).join(', ') + " are supported.");
    const requestedLang = params?.lang ?? 'en';
    const availableLanguages = DeckService.getLanguagesForEditionVersion(edition, version);
    const lang = availableLanguages.includes(requestedLang) ? requestedLang : 'en';
    if (!DeckService.hasLanguage(edition, lang)) error(
      404, "Language not found for " + edition + ". Only: " + DeckService.getLanguages(edition).join(', ') + " are supported.");
    const asvsVersion = DeckConfigService.getAsvsVersion(edition, version);

    let capecData = undefined;
    if (DeckConfigService.hasCapecData(edition, version)) {
      capecData = CapecService.getCapecData(edition, version);
    }

    const fixedCode = legacyCardCodeFix(params.card.toUpperCase());
    const cards = new DeckService().getCardDataForEditionVersionLang(edition, version, lang);
    const card = cards.get(fixedCode);

    const metadata: PageMetadata = {
        title: card
            ? `OWASP Cornucopia - ${Text.convertToTitleCase(card.suitName)} (${fixedCode})`
            : `OWASP Cornucopia - ${edition}`,
        description: card?.desc || `OWASP Cornucopia ${edition} card ${fixedCode}`,
        keywords: `OWASP, Cornucopia, ${edition}, ${fixedCode}`,
        canonicalUrl: `https://cornucopia.owasp.org/edition/${encodeURIComponent(edition)}/${encodeURIComponent(fixedCode)}/${encodeURIComponent(version)}/${encodeURIComponent(lang)}`,
        type: 'website',
    };

    const versions = DeckService.getVersions(edition);

    return {
      metadata,
      edition,
      versions,
      languagesByVersion: buildVersionLanguages(versions, (v) =>
        DeckService.getLanguagesForEditionVersion(edition, v)
      ),
      lang,
      card: fixedCode,
      cards,
      asvsVersion,
      routes: new Map<string, Route[]>([
        ['ASVSRoutes', FileSystemHelper.ASVSRouteMap(asvsVersion)]
      ]),
      mappingData: new Map<string, unknown>([
        [`${edition}`, (new MappingService()).getCardMappingForAllVersions().get(`${edition}-${version}`)]
      ]),
      languages: availableLanguages,
      capecData,
      cardImages: getCardImagesByEdition(),
      suitStyling: getSuitStylingByEdition(),
      editionName: DeckConfigService.getFullName(edition),
      howToPlayLink: DeckConfigService.getHowToPlayLink(edition)
    };

    function legacyCardCodeFix(card: string) {
      return card.replace('COM', 'CM').replace('CO', 'C').replace('DVE', 'VE').replace('AC', 'AT');
    }

});
