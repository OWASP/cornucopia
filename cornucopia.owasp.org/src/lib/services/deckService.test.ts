
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { DeckService } from './deckService';
import type { Card } from '$domain/card/card';
import fs from 'fs';
import { FileSystemHelper } from '$lib/filesystem/fileSystemHelper';
import { MappingService } from './mappingService';
import { DeckConfigService } from './deckConfigService';

vi.mock('fs');
vi.mock('$lib/filesystem/fileSystemHelper');
vi.mock('./mappingService');
vi.mock('./deckConfigService');


const FAKE_DECK_CONFIGS = [
    { edition: 'mobileapp', versions: [{ version: '1.1' }] },
    { edition: 'webapp', versions: [{ version: '2.2' }, { version: '3.0' }] },
    { edition: 'companion', versions: [{ version: '1.0' }] },
    { edition: 'eop', versions: [{ version: '5.0' }] },
    { edition: 'dbd', versions: [{ version: '1.0' }] }
];


const FAKE_SOURCE_FILES = [
    'mobileapp-cards-1.1-en.yaml', 'mobileapp-cards-1.1-hi.yaml', 'mobileapp-cards-1.1-uk.yaml',
    'webapp-cards-2.2-en.yaml', 'webapp-cards-2.2-es.yaml', 'webapp-cards-2.2-fr.yaml',
    'webapp-cards-2.2-it.yaml', 'webapp-cards-2.2-nl.yaml', 'webapp-cards-2.2-no_nb.yaml',
    'webapp-cards-2.2-pt_br.yaml', 'webapp-cards-2.2-pt_pt.yaml', 'webapp-cards-2.2-ru.yaml',
    'webapp-cards-3.0-en.yaml', 'webapp-cards-3.0-es.yaml', 'webapp-cards-3.0-fa.yaml', 'webapp-cards-3.0-fr.yaml',
    'webapp-cards-3.0-hi.yaml', 'webapp-cards-3.0-it.yaml', 'webapp-cards-3.0-nl.yaml',
    'webapp-cards-3.0-no_nb.yaml', 'webapp-cards-3.0-pt_br.yaml', 'webapp-cards-3.0-pt_pt.yaml',
    'webapp-cards-3.0-ru.yaml', 'webapp-cards-3.0-uk.yaml',
    'companion-cards-1.0-en.yaml',
    'eop-cards-5.0-en.yaml', 'eop-cards-5.0-es.yaml', 'eop-cards-5.0-ru.yaml',
    'dbd-cards-1.0-en.yaml'
];

const EDITION_DISPLAY_NAMES: Record<string, string> = {
    webapp: 'OWASP Cornucopia',
    mobileapp: 'OWASP Cornucopia',
    companion: 'OWASP Cornucopia',
    dbd: 'Cornucopia',
    eop: 'Elevation of Privilege'
};

describe('DeckService tests', () => {
    beforeEach(() => {
        DeckService.clear();
        vi.clearAllMocks();

        vi.mocked(DeckConfigService.getDeckConfigs).mockReturnValue(FAKE_DECK_CONFIGS as any);
        vi.mocked(DeckConfigService.getDraftLanguages).mockReturnValue([]);
        vi.mocked(DeckConfigService.getDisplayName).mockImplementation(
            (edition: string) => EDITION_DISPLAY_NAMES[edition] ?? edition
        );
        vi.mocked(DeckConfigService.isExternal).mockImplementation((edition: string) => edition === 'dbd');
        vi.mocked(FileSystemHelper.hasDir).mockReturnValue(true);
        vi.mocked(FileSystemHelper.getFiles).mockReturnValue(FAKE_SOURCE_FILES);
    });

    afterEach(() => {
        DeckService.clear();
    });

    describe('hasEdition', () => {
        it('should return true for webapp edition', () => {
            expect(DeckService.hasEdition('webapp')).toBe(true);
        });

        it('should return true for mobileapp edition', () => {
            expect(DeckService.hasEdition('mobileapp')).toBe(true);
        });

        it('should return true for companion edition', () => {
            expect(DeckService.hasEdition('companion')).toBe(true);
        });

        it('should return true for eop edition', () => {
            expect(DeckService.hasEdition('eop')).toBe(true);
        });

        it('should return false for unknown edition', () => {
            expect(DeckService.hasEdition('unknown')).toBe(false);
        });

        it('should return false for empty string', () => {
            expect(DeckService.hasEdition('')).toBe(false);
        });
    }, 10000);

    describe('hasBrowsableEdition and getBrowsableEditions', () => {
        it('returns true for browsable editions and false for external or unknown editions', () => {
            expect(DeckService.hasBrowsableEdition('webapp')).toBe(true);
            expect(DeckService.hasBrowsableEdition('mobileapp')).toBe(true);
            expect(DeckService.hasBrowsableEdition('companion')).toBe(true);
            expect(DeckService.hasBrowsableEdition('eop')).toBe(true);
            expect(DeckService.hasBrowsableEdition('dbd')).toBe(false);
            expect(DeckService.hasBrowsableEdition('unknown')).toBe(false);
            expect(DeckService.hasBrowsableEdition('')).toBe(false);
        });

        it('lists only non-external latest editions', () => {
            expect(DeckService.getBrowsableEditions()).toEqual([
                'mobileapp',
                'webapp',
                'companion',
                'eop'
            ]);
        });
    });

    describe('hasVersion', () => {
        it('should return true for webapp version 2.2', () => {
            expect(DeckService.hasVersion('webapp', '2.2')).toBe(true);
        });

        it('should return true for webapp version 3.0', () => {
            expect(DeckService.hasVersion('webapp', '3.0')).toBe(true);
        });

        it('should return true for mobileapp version 1.1', () => {
            expect(DeckService.hasVersion('mobileapp', '1.1')).toBe(true);
        });

        it('should return true for companion version 1.0', () => {
            expect(DeckService.hasVersion('companion', '1.0')).toBe(true);
        });

        it('should return true for eop version 5.0', () => {
            expect(DeckService.hasVersion('eop', '5.0')).toBe(true);
        });

        it('should return false for invalid version', () => {
            expect(DeckService.hasVersion('webapp', '1.0')).toBe(false);
        });

        it('should return false for unknown edition', () => {
            expect(DeckService.hasVersion('unknown', '2.2')).toBe(false);
        });
    }, 10000);

    describe('hasLanguage', () => {
        it('should return true for webapp with en', () => {
            expect(DeckService.hasLanguage('webapp', 'en')).toBe(true);
        });

        it('should return true for webapp with es', () => {
            expect(DeckService.hasLanguage('webapp', 'es')).toBe(true);
        });

        it('should return true for webapp with fr', () => {
            expect(DeckService.hasLanguage('webapp', 'fr')).toBe(true);
        });

        it('should return true for webapp with nl', () => {
            expect(DeckService.hasLanguage('webapp', 'nl')).toBe(true);
        });

        it('should return true for webapp with no_nb', () => {
            expect(DeckService.hasLanguage('webapp', 'no_nb')).toBe(true);
        });

        it('should return true for webapp with pt_br', () => {
            expect(DeckService.hasLanguage('webapp', 'pt_br')).toBe(true);
        });

        it('should return true for webapp with pt_pt', () => {
            expect(DeckService.hasLanguage('webapp', 'pt_pt')).toBe(true);
        });

        it('should return true for webapp with ru', () => {
            expect(DeckService.hasLanguage('webapp', 'ru')).toBe(true);
        });

        it('should return true for webapp with it', () => {
            expect(DeckService.hasLanguage('webapp', 'it')).toBe(true);
        });

        it('should return true for mobileapp with en', () => {
            expect(DeckService.hasLanguage('mobileapp', 'en')).toBe(true);
        });

        it('should return true for companion with en', () => {
            expect(DeckService.hasLanguage('companion', 'en')).toBe(true);
        });

        it('should return true for eop with en', () => {
            expect(DeckService.hasLanguage('eop', 'en')).toBe(true);
        });

        it('should return false for mobileapp with es', () => {
            expect(DeckService.hasLanguage('mobileapp', 'es')).toBe(false);
        });

        it('should return false for unknown language', () => {
            expect(DeckService.hasLanguage('webapp', 'de')).toBe(false);
        });

        it('should return false for unknown edition', () => {
            expect(DeckService.hasLanguage('unknown', 'en')).toBe(false);
        });
    }, 10000);

    describe('getDecks', () => {
        // lang order is alphabetical now - it comes from file discovery, not a hardcoded array.
        it('should return all available decks', () => {
            const decks = DeckService.getDecks();
            expect(decks).toHaveLength(6);
            expect(decks).toContainEqual({ edition: 'mobileapp', version: '1.1', lang: ['en', 'hi', 'uk'] });
            expect(decks).toContainEqual({ edition: 'companion', version: '1.0', lang: ['en'] });
            expect(decks).toContainEqual({ edition: 'eop', version: '5.0', lang: ['en', 'es', 'ru'] });
            expect(decks).toContainEqual({ edition: 'dbd', version: '1.0', lang: ['en'] });
            expect(decks).toContainEqual({
                edition: 'webapp',
                version: '2.2',
                lang: ['en', 'es', 'fr', 'it', 'nl', 'no_nb', 'pt_br', 'pt_pt', 'ru']
            });
            expect(decks).toContainEqual({ edition: 'webapp', version: '3.0', lang: ['en', 'es', 'fa', 'fr', 'hi', 'it', 'nl', 'no_nb', 'pt_br', 'pt_pt', 'ru', 'uk'] });
        });

        it('should skip editions/versions with no discovered languages and omit them from the latest decks', () => {
            vi.mocked(FileSystemHelper.hasDir).mockReturnValue(false);

            const decks = DeckService.getDecks();
            expect(decks).toHaveLength(0);

            const latestEditions = DeckService.getLatestEditions();
            expect(latestEditions).toHaveLength(0);
        });
    }, 10000);

    describe('getLatestVersion', () => {
        it('should return 3.0 for webapp', () => {
            expect(DeckService.getLatestVersion('webapp')).toBe('3.0');
        });

        it('should return 1.1 for mobileapp', () => {
            expect(DeckService.getLatestVersion('mobileapp')).toBe('1.1');
        });

        it('should return 1.0 for companion', () => {
            expect(DeckService.getLatestVersion('companion')).toBe('1.0');
        });

        it('should return 5.0 for eop', () => {
            expect(DeckService.getLatestVersion('eop')).toBe('5.0');
        });

        it('should return 3.0 as default for unknown edition', () => {
            expect(DeckService.getLatestVersion('unknown')).toBe('3.0');
        });
    }, 10000);

    describe('getLatestEditions', () => {
        it('should return array of latest editions', () => {
            const editions = DeckService.getLatestEditions();
            expect(editions).toHaveLength(5);
            expect(editions).toContain('webapp');
            expect(editions).toContain('mobileapp');
            expect(editions).toContain('companion');
            expect(editions).toContain('eop');
        });
    }, 10000);

    describe('getLanguages', () => {
        it('should return all languages for webapp', () => {
            const languages = DeckService.getLanguages('webapp');
            expect(languages).toContain('en');
            expect(languages).toContain('es');
            expect(languages).toContain('fr');
            expect(languages).toContain('nl');
            expect(languages).toContain('no_nb');
            expect(languages).toContain('pt_br');
            expect(languages).toContain('pt_pt');
            expect(languages).toContain('ru');
            expect(languages).toContain('it');
        });

       it('should return all languages for mobileapp', () => {
           const languages = DeckService.getLanguages('mobileapp');
           expect(languages).toEqual(['en', 'hi', 'uk']);
        });

        it('should return en for companion', () => {
            const languages = DeckService.getLanguages('companion');
            expect(languages).toContain('en');
        });

        it('should return en for eop', () => {
            const languages = DeckService.getLanguages('eop');
            expect(languages).toContain('en');
        });

        it('should return en for dbd', () => {
            const languages = DeckService.getLanguages('dbd');
            expect(languages).toContain('en');
        });

        it('should return default en for unknown edition', () => {
            const languages = DeckService.getLanguages('unknown');
            expect(languages).toEqual(['en']);
        });
    }, 10000);

    describe('getLanguagesForEditionVersion', () => {
        it('should return all languages for webapp version 2.2', () => {
            const languages = DeckService.getLanguagesForEditionVersion('webapp', '2.2');
            expect(languages).toEqual(['en', 'es', 'fr', 'it', 'nl', 'no_nb', 'pt_br', 'pt_pt', 'ru']);
        });

        it('should return all supported languages for webapp version 3.0', () => {
             const languages = DeckService.getLanguagesForEditionVersion('webapp', '3.0');
             expect(languages).toEqual(['en', 'es', 'fa', 'fr', 'hi', 'it', 'nl', 'no_nb', 'pt_br', 'pt_pt', 'ru', 'uk']);
        });
       it('should return all supported languages for mobileapp version 1.1', () => {
            const languages = DeckService.getLanguagesForEditionVersion('mobileapp', '1.1');
            expect(languages).toEqual(['en', 'hi', 'uk']);
    });

        it('should return only en for companion version 1.0', () => {
            const languages = DeckService.getLanguagesForEditionVersion('companion', '1.0');
            expect(languages).toEqual(['en']);
        });

        it('should return all supported languages for eop version 5.0', () => {
            const languages = DeckService.getLanguagesForEditionVersion('eop', '5.0');
            expect(languages).toEqual(['en', 'es', 'ru']);
        });

        it('should return empty array for unknown version', () => {
            const languages = DeckService.getLanguagesForEditionVersion('webapp', '1.0');
            expect(languages).toEqual([]);
        });

        it('should return empty array for unknown edition', () => {
            const languages = DeckService.getLanguagesForEditionVersion('unknown', '2.2');
            expect(languages).toEqual([]);
        });
    }, 10000);

    describe('getVersions', () => {
        it('should return all versions for webapp', () => {
            const versions = DeckService.getVersions('webapp');
            expect(versions).toContain('2.2');
            expect(versions).toContain('3.0');
            expect(versions).toHaveLength(2);
        });

        it('should return version for mobileapp', () => {
            const versions = DeckService.getVersions('mobileapp');
            expect(versions).toEqual(['1.1']);
        });

        it('should return version for companion', () => {
            const versions = DeckService.getVersions('companion');
            expect(versions).toEqual(['1.0']);
            });

        it('should return version for eop', () => {
            const versions = DeckService.getVersions('eop');
            expect(versions).toEqual(['5.0']);
        });

        it('should return empty array for unknown edition', () => {
            const versions = DeckService.getVersions('unknown');
            expect(versions).toEqual([]);
        });
    }, 10000);

    describe('getCards', () => {
        let deckService: DeckService;

        beforeEach(() => {
            deckService = new DeckService();
        });

        it('should return cards from cache if available', () => {
            const mockCards = new Map<string, Card>();
            mockCards.set('card1', { id: 'card1', edition: 'webapp' } as Card);

            DeckService['cache'].push({ lang: 'en', version: 'latest', data: mockCards });

            const result = deckService.getCards('en');
            expect(result).toBe(mockCards);
            expect(result.size).toBe(1);
        });

        it('should load cards if not in cache', () => {
            vi.mocked(FileSystemHelper.hasFile).mockReturnValue(true);
            vi.mocked(FileSystemHelper.hasDir).mockReturnValue(true);

            const mockYamlContent = `
suits:
  - id: suit1
    name: Test Suit
    cards:
      - id: card1
        value: A
        desc: Test card
`;
            vi.mocked(fs.readFileSync).mockReturnValue(mockYamlContent);

            const mockMapping = {
                suits: {
                    '0': { name: 'Test Suit' }
                }
            };
            vi.mocked(MappingService.prototype.getCardMapping).mockReturnValue(mockMapping as unknown);

            const result = deckService.getCards('en');
            expect(result).toBeInstanceOf(Map);
        });

        it('should return fully-merged cards on second call (cache must not be poisoned by partial result)', () => {
            const mobileCard = { id: 'MOBILE-1', edition: 'mobileapp' } as Card;
            const webCard = { id: 'WEB-1', edition: 'webapp' } as Card;

            vi.spyOn(deckService, 'getCardDataForEditionVersionLang').mockImplementation(
                (edition: string, _version: string, _lang: string) => {
                    if (edition === 'mobileapp') return new Map([['MOBILE-1', mobileCard]]);
                    if (edition === 'webapp') return new Map([['WEB-1', webCard]]);
                    return new Map();
                }
            );

            // First call -> populates cache
            const firstResult = deckService.getCards('en');
            expect(firstResult.has('MOBILE-1')).toBe(true);
            expect(firstResult.has('WEB-1')).toBe(true);

            // Second call -> must hit cache with fully-merged result, not a partial one
            const secondResult = deckService.getCards('en');
            expect(secondResult.has('MOBILE-1')).toBe(true);
            expect(secondResult.has('WEB-1')).toBe(true);
        });
    }, 10000);

    describe('getCardDataForEditionVersionLang', () => {
        let deckService: DeckService;

        beforeEach(() => {
            deckService = new DeckService();
            vi.clearAllMocks();
        });

        it('should return empty map if card file does not exist', () => {
            vi.mocked(FileSystemHelper.hasFile).mockReturnValue(false);

            const result = deckService.getCardDataForEditionVersionLang('webapp', '2.2', 'en');
            expect(result.size).toBe(0);
        });

        it('should load and parse card data correctly', () => {
            vi.mocked(FileSystemHelper.hasFile).mockReturnValue(true);
            vi.mocked(FileSystemHelper.hasDir).mockReturnValue(true);

            const mockYamlContent = `
suits:
  - id: dv
    name: Data Validation
    cards:
      - id: DV-A
        value: A
        desc: Test card description
`;

            const mockTechnicalNote = '---\n---\nTechnical note content';
            const mockExplanation = '---\n---\nExplanation content';

            vi.mocked(fs.readFileSync)
                .mockReturnValueOnce(mockYamlContent)
                .mockReturnValueOnce(mockTechnicalNote)
                .mockReturnValueOnce(mockExplanation);

            const mockMapping = {
                suits: {
                    '0': { name: 'Data Validation' }
                }
            };
            vi.mocked(MappingService.prototype.getCardMapping).mockReturnValue(mockMapping as unknown);

            const result = deckService.getCardDataForEditionVersionLang('webapp', '2.2', 'en');

            expect(result.size).toBe(1);
            const card = result.get('DV-A');
            expect(card).toBeDefined();
            expect(card?.id).toBe('DV-A');
            expect(card?.edition).toBe('webapp');
            expect(card?.version).toBe('2.2');
            expect(card?.language).toBe('en');
            expect(card?.suitName).toBe('Data Validation');
        });

        it('should use English directory if language directory does not exist', () => {
            vi.mocked(FileSystemHelper.hasFile).mockReturnValue(true);
            vi.mocked(FileSystemHelper.hasDir)
                .mockReturnValueOnce(false)  // Spanish dir doesn't exist
                .mockReturnValueOnce(true);  // English dir exists

            const mockYamlContent = `
suits:
  - id: at
    name: Authentication
    cards:
      - id: AT-K
        value: K
        desc: Auth card
`;

            const mockTechnicalNote = '---\n---\nTech note';
            const mockExplanation = '---\n---\nExplanation';

            vi.mocked(fs.readFileSync)
                .mockReturnValueOnce(mockYamlContent)
                .mockReturnValueOnce(mockTechnicalNote)
                .mockReturnValueOnce(mockExplanation);

            const mockMapping = {
                suits: {
                    '0': { name: 'Authentication' }
                }
            };
            vi.mocked(MappingService.prototype.getCardMapping).mockReturnValue(mockMapping as unknown);

            const result = deckService.getCardDataForEditionVersionLang('webapp', '2.2', 'es');
            expect(result.size).toBe(1);
        });

        it('should handle navigation for first card', () => {
            vi.mocked(FileSystemHelper.hasFile).mockReturnValue(true);
            vi.mocked(FileSystemHelper.hasDir).mockReturnValue(true);

            const mockYamlContent = `
suits:
  - id: suit1
    name: First Suit
    cards:
      - id: FIRST-CARD
        value: A
        desc: First card
  - id: suit2
    name: Last Suit
    cards:
      - id: LAST-CARD
        value: K
        desc: Last card
`;

            const mockTechnicalNote = '---\n---\nContent';
            const mockExplanation = '---\n---\nContent';

            vi.mocked(fs.readFileSync)
                .mockReturnValue(mockYamlContent)
                .mockReturnValueOnce(mockYamlContent)
                .mockReturnValueOnce(mockTechnicalNote)
                .mockReturnValueOnce(mockExplanation)
                .mockReturnValueOnce(mockTechnicalNote)
                .mockReturnValueOnce(mockExplanation);

            const mockMapping = {
                suits: {
                    '0': { name: 'First Suit' },
                    '1': { name: 'Last Suit' }
                }
            };
            vi.mocked(MappingService.prototype.getCardMapping).mockReturnValue(mockMapping as unknown);

            const result = deckService.getCardDataForEditionVersionLang('webapp', '2.2', 'en');

            const firstCard = result.get('FIRST-CARD');
            expect(firstCard?.prevous).toBe('LAST-CARD');
        });

        it('should handle navigation for last card', () => {
            vi.mocked(FileSystemHelper.hasFile).mockReturnValue(true);
            vi.mocked(FileSystemHelper.hasDir).mockReturnValue(true);

            const mockYamlContent = `
suits:
  - id: suit1
    name: First Suit
    cards:
      - id: FIRST-CARD
        value: A
        desc: First card
  - id: suit2
    name: Last Suit
    cards:
      - id: LAST-CARD
        value: K
        desc: Last card
`;

            const mockTechnicalNote = '---\n---\nContent';
            const mockExplanation = '---\n---\nContent';

            vi.mocked(fs.readFileSync)
                .mockReturnValue(mockYamlContent)
                .mockReturnValueOnce(mockYamlContent)
                .mockReturnValueOnce(mockTechnicalNote)
                .mockReturnValueOnce(mockExplanation)
                .mockReturnValueOnce(mockTechnicalNote)
                .mockReturnValueOnce(mockExplanation);

            const mockMapping = {
                suits: {
                    '0': { name: 'First Suit' },
                    '1': { name: 'Last Suit' }
                }
            };
            vi.mocked(MappingService.prototype.getCardMapping).mockReturnValue(mockMapping as unknown);

            const result = deckService.getCardDataForEditionVersionLang('webapp', '2.2', 'en');

            const lastCard = result.get('LAST-CARD');
            expect(lastCard?.next).toBe('FIRST-CARD');
        });

        it('should retain card if technical note file is missing', () => {
            vi.mocked(FileSystemHelper.hasFile).mockReturnValue(true);
            vi.mocked(FileSystemHelper.hasDir).mockReturnValue(true);

            const mockYamlContent = `
suits:
  - id: suit1
    name: Test Suit
    cards:
      - id: CARD-1
        value: A
        desc: Card 1
`;

            vi.mocked(fs.readFileSync)
                .mockReturnValueOnce(mockYamlContent)
                .mockImplementationOnce(() => {
                    throw new Error('File not found');
                });

            const mockMapping = {
                suits: {
                    '0': { name: 'Test Suit' }
                }
            };
            vi.mocked(MappingService.prototype.getCardMapping).mockReturnValue(mockMapping as unknown);

            const consoleWarnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});

            const result = deckService.getCardDataForEditionVersionLang('webapp', '2.2', 'en');

            expect(result.size).toBe(1);
            expect(consoleWarnSpy).toHaveBeenCalled();

            consoleWarnSpy.mockRestore();
        });

        it('should retain card if explanation file is missing', () => {
            vi.mocked(FileSystemHelper.hasFile).mockReturnValue(true);
            vi.mocked(FileSystemHelper.hasDir).mockReturnValue(true);

            const mockYamlContent = `
suits:
  - id: suit1
    name: Test Suit
    cards:
      - id: CARD-1
        value: A
        desc: Card 1
`;

            const mockTechnicalNote = '---\n---\nContent';

            vi.mocked(fs.readFileSync)
                .mockReturnValueOnce(mockYamlContent)
                .mockReturnValueOnce(mockTechnicalNote)
                .mockImplementationOnce(() => {
                    throw new Error('File not found');
                });

            const mockMapping = {
                suits: {
                    '0': { name: 'Test Suit' }
                }
            };
            vi.mocked(MappingService.prototype.getCardMapping).mockReturnValue(mockMapping as unknown);

            const consoleWarnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});

            const result = deckService.getCardDataForEditionVersionLang('webapp', '2.2', 'en');

            expect(result.size).toBe(1);
            expect(consoleWarnSpy).toHaveBeenCalled();

            consoleWarnSpy.mockRestore();
        });

        it('should cache loaded cards', () => {
            vi.mocked(FileSystemHelper.hasFile).mockReturnValue(true);
            vi.mocked(FileSystemHelper.hasDir).mockReturnValue(true);

            const mockYamlContent = `
suits:
  - id: suit1
    name: Test Suit
    cards:
      - id: CARD-1
        value: A
        desc: Card 1
`;

            const mockTechnicalNote = '---\n---\nContent';
            const mockExplanation = '---\n---\nContent';

            vi.mocked(fs.readFileSync)
                .mockReturnValueOnce(mockYamlContent)
                .mockReturnValueOnce(mockTechnicalNote)
                .mockReturnValueOnce(mockExplanation);

            const mockMapping = {
                suits: {
                    '0': { name: 'Test Suit' }
                }
            };
            vi.mocked(MappingService.prototype.getCardMapping).mockReturnValue(mockMapping as unknown);

            const consoleLogSpy = vi.spyOn(console, 'log').mockImplementation(() => {});

            const firstLoad = deckService.getCardDataForEditionVersionLang('webapp', '2.2', 'en');
            const secondLoad = deckService.getCardDataForEditionVersionLang('webapp', '2.2', 'en');

            expect(consoleLogSpy).toHaveBeenCalledTimes(1);
            expect(consoleLogSpy).toHaveBeenCalledWith(
                expect.stringContaining('Caching cards for webapp 2.2 en')
            );
            expect(secondLoad).toBe(firstLoad);
            expect(fs.readFileSync).toHaveBeenCalledTimes(3);
            expect(DeckService['cache']).toHaveLength(1);

            consoleLogSpy.mockRestore();
        });

        it('should warn and return empty map if card file is missing', () => {
    vi.mocked(FileSystemHelper.hasFile).mockReturnValue(false);

    const consoleWarnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});

    const deckService = new DeckService();
    const result = deckService.getCardDataForEditionVersionLang('webapp', '2.2', 'en');

    expect(result.size).toBe(0);
    expect(consoleWarnSpy).toHaveBeenCalled();

    consoleWarnSpy.mockRestore();
});

it('should use "unknown" fallback when card id is missing on technical note read error', () => {
            vi.mocked(FileSystemHelper.hasFile).mockReturnValue(true);
            vi.mocked(FileSystemHelper.hasDir).mockReturnValue(true);

            const mockYamlContent = `
suits:
  - id: suit1
    name: Test Suit
    cards:
      - value: A
        desc: Card without id
`;

            vi.mocked(fs.readFileSync)
                .mockReturnValueOnce(mockYamlContent)
                .mockImplementationOnce(() => {
                    throw new Error('Technical note missing');
                });

            const mockMapping = {
                suits: {
                    '0': { name: 'Test Suit' }
                }
            };
            vi.mocked(MappingService.prototype.getCardMapping).mockReturnValue(mockMapping as any);

            const consoleWarnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});

            const deckServiceInstance = new DeckService();
            const result = deckServiceInstance.getCardDataForEditionVersionLang('webapp', '2.2', 'en');

            expect(result.size).toBe(1);
            expect(consoleWarnSpy).toHaveBeenCalledWith(expect.stringContaining('unknown'));

            consoleWarnSpy.mockRestore();
        });

        it('should use "unknown" fallback when card id is missing on explanation read error', () => {
            vi.mocked(FileSystemHelper.hasFile).mockReturnValue(true);
            vi.mocked(FileSystemHelper.hasDir).mockReturnValue(true);

            const mockYamlContent = `
suits:
  - id: suit1
    name: Test Suit
    cards:
      - value: A
        desc: Card without id
`;

            const mockTechnicalNote = '---\n---\nSome content';

            vi.mocked(fs.readFileSync)
                .mockReturnValueOnce(mockYamlContent)
                .mockReturnValueOnce(mockTechnicalNote)
                .mockImplementationOnce(() => {
                    throw new Error('Explanation missing');
                });

            const mockMapping = {
                suits: {
                    '0': { name: 'Test Suit' }
                }
            };
            vi.mocked(MappingService.prototype.getCardMapping).mockReturnValue(mockMapping as any);

            const consoleWarnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});

            const deckServiceInstance = new DeckService();
            const result = deckServiceInstance.getCardDataForEditionVersionLang('webapp', '2.2', 'en');

            expect(result.size).toBe(1);
            expect(consoleWarnSpy).toHaveBeenCalledWith(expect.stringContaining('unknown'));

            consoleWarnSpy.mockRestore();
        });

        it('should handle generic markdown read error gracefully', () => {
    vi.mocked(FileSystemHelper.hasFile).mockReturnValue(true);
    vi.mocked(FileSystemHelper.hasDir).mockReturnValue(true);

    const mockYamlContent = `
suits:
  - id: suit1
    name: Test Suit
    cards:
      - id: CARD-1
        value: A
        desc: Card 1
`;

    // First call -> YAML
    // Second call -> throw error (simulate markdown failure)
    vi.mocked(fs.readFileSync)
        .mockReturnValueOnce(mockYamlContent)
        .mockImplementationOnce(() => {
            throw new Error('Markdown read failed');
        });

    const mockMapping = {
        suits: {
            '0': { name: 'Test Suit' }
        }
    };
    vi.mocked(MappingService.prototype.getCardMapping).mockReturnValue(mockMapping as unknown);

    const consoleWarnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});

    const deckService = new DeckService();
    const result = deckService.getCardDataForEditionVersionLang('webapp', '2.2', 'en');

    expect(result.size).toBe(1);
    expect(consoleWarnSpy).toHaveBeenCalled();

    consoleWarnSpy.mockRestore();
});
        it('should handle navigation for a middle card in the same suit', () => {
            vi.mocked(FileSystemHelper.hasFile).mockReturnValue(true);
            vi.mocked(FileSystemHelper.hasDir).mockReturnValue(true);

            const mockYamlContent = `
suits:
  - id: suit1
    name: Test Suit
    cards:
      - id: CARD-1
        value: A
        desc: First card
      - id: CARD-2
        value: 2
        desc: Middle card
      - id: CARD-3
        value: 3
        desc: Last card
`;

            const mockTechnicalNote = '---\n---\nTechnical note content';
            const mockExplanation = '---\n---\nExplanation content';

            vi.mocked(fs.readFileSync)
                .mockReturnValueOnce(mockYamlContent)
                .mockReturnValueOnce(mockTechnicalNote)
                .mockReturnValueOnce(mockExplanation)
                .mockReturnValueOnce(mockTechnicalNote)
                .mockReturnValueOnce(mockExplanation)
                .mockReturnValueOnce(mockTechnicalNote)
                .mockReturnValueOnce(mockExplanation);

            const mockMapping = {
                suits: {
                    '0': { name: 'Test Suit' }
                }
            };
            vi.mocked(MappingService.prototype.getCardMapping).mockReturnValue(mockMapping as any);

            const result = deckService.getCardDataForEditionVersionLang('webapp', '2.2', 'en');

            expect(result.size).toBe(3);

            const middleCard = result.get('CARD-2');
            expect(middleCard).toBeDefined();
            expect(middleCard?.prevous).toBe('CARD-1');
            expect(middleCard?.next).toBe('CARD-3');
        });

    }, 10000);

    describe('clear', () => {
        it('should clear the cache', () => {
            DeckService['cache'].push({ lang: 'en', data: new Map(), version: 'latest' });
            expect(DeckService['cache'].length).toBe(1);

            DeckService.clear();

            expect(DeckService['cache'].length).toBe(0);
        });
    }, 10000);
});
