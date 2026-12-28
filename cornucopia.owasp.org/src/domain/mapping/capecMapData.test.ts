import fs from 'node:fs';
import path from 'node:path';
import * as yaml from 'js-yaml';
import { describe, expect, it } from 'vitest';

type MappingFile = {
    suits: { cards: { id: string; capec_map?: Record<string, { owasp_asvs?: string[] }> }[] }[];
};

const file = path.resolve('../source/webapp-mappings-3.0.yaml');

describe('webapp 3.0 capec_map data', () => {
    it('lists every ASVS requirement only once per CAPEC entry', () => {
        const data = yaml.load(fs.readFileSync(file, 'utf8'), { schema: yaml.FAILSAFE_SCHEMA }) as MappingFile;
        const duplicates = data.suits
            .flatMap((suit) => suit.cards)
            .flatMap((card) =>
                Object.entries(card.capec_map ?? {})
                    .filter(([, { owasp_asvs = [] }]) => new Set(owasp_asvs).size !== owasp_asvs.length)
                    .map(([capec]) => `${card.id}/${capec}`)
            );

        expect(duplicates).toEqual([]);
    });
});
