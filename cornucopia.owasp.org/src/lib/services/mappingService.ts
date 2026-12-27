import fs from 'fs';
import * as yaml from "js-yaml";
import path from "path";
import { DeckService } from "$lib/services/deckService";

const __dirname = path.resolve(path.dirname(''));

type MappingCacheEntry = {
    edition: string;
    version: string;
    data: unknown;
};

export class MappingService {
    private static mappings: MappingCacheEntry[] = [];
    private static path: string = '/../source/';

    private loadMappingData(edition: string, version: string): unknown
    {
        const cached = MappingService.mappings.find(
            (mapping) => mapping.edition === edition && mapping.version === version
        );
        if (cached) {
            return cached.data;
        }

        try {
            const yamlData = fs.readFileSync(
                `${__dirname}${MappingService.path}${edition}-mappings-${version}.yaml`,
                'utf8'
            );
            const data = yaml.load(yamlData, { schema: yaml.FAILSAFE_SCHEMA });
            MappingService.mappings.push({ edition, version, data });
            return data;
        } catch (e) {
            console.error(`Failed to load mapping for ${edition}-${version}:`, e);
            return undefined;
        }
    }

    public getLatestsCardMappingData(edition: string)
    {
        return this.loadMappingData(edition, DeckService.getLatestVersion(edition));
    }

    public getCardMapping(edition: string, version: string): unknown
    {
        return this.getCardMappingForAllVersions().get(`${edition}-${version}`);
    }

    public getCardMappingDataAllVersions()
    {
        DeckService.getDecks().forEach((deck) => {
            this.loadMappingData(deck.edition, deck.version);
        });

        return MappingService.mappings;
    }

    public getCardMappingForLatestEdtions(): Map<string, unknown>
    {
        const decks = new Map<string, unknown>();
        DeckService.getLatestEditions().forEach((edition) => {
            const data = this.getLatestsCardMappingData(edition);
            if (data) {
                decks.set(edition, data);
            }
        });
        return decks;
    }

    public getCardMappingForAllVersions(): Map<string, unknown>
    {
        const mapping = new Map<string, unknown>();

        DeckService.getDecks().forEach((deck) => {
            const mappingData = this.loadMappingData(deck.edition, deck.version);
            if (mappingData) {
                mapping.set(`${deck.edition}-${deck.version}`, mappingData);
            }
        });
        return mapping;
    }

    public static clear(): void
    {
        MappingService.mappings = [];
    }
}
