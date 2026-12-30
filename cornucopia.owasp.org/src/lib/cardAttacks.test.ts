import { describe, expect, it, vi } from 'vitest';
import { render } from 'svelte/server';
import { readable } from 'svelte/store';

vi.mock('$app/paths', () => ({ resolve: (p: string) => p }));
vi.mock('$lib/stores/stores', () => ({
    readTranslation: () =>
        readable((key: string) =>
            key === 'cards.mappings.no_attacks' ? 'No attacks registered!' : key
        ),
}));

import { GetCardAttacks, getAttackHref } from './cardAttacks';
import Attacks from '$lib/components/attacks.svelte';

describe('cardAttacks and Attacks rendering', () => {
    it('returns matching attacks with clean slugs without relative ../attacks/ prefixes', () => {
        const attacks = GetCardAttacks('VE3');
        expect(attacks.length).toBeGreaterThan(0);
        expect(attacks).toContainEqual({
            name: 'SQL Injection',
            url: 'sql-injection',
        });
        for (const attack of attacks) {
            expect(attack.url.startsWith('../')).toBe(false);
        }
    });

    it('returns an empty array for cards without registered attacks', () => {
        expect(GetCardAttacks('JOA')).toEqual([]);
    });

    it('builds direct /taxonomy/attacks/<slug> hrefs and normalizes legacy prefixes', () => {
        expect(getAttackHref('sql-injection')).toBe('/taxonomy/attacks/sql-injection');
        expect(getAttackHref('../attacks/sql-injection/')).toBe('/taxonomy/attacks/sql-injection');
        expect(getAttackHref('')).toBe('/taxonomy/attacks');
    });

    it('renders direct /taxonomy/attacks/<slug> anchor hrefs in Attacks component and fallback text when empty', () => {
        const { body } = render(Attacks, {
            props: {
                attacks: [{ name: 'SQL Injection', url: 'sql-injection' }],
            },
        });
        expect(body).toContain('href="/taxonomy/attacks/sql-injection"');
        expect(body).toContain('SQL Injection');

        const emptyRender = render(Attacks, { props: { attacks: [] } });
        expect(emptyRender.body).toContain('No attacks registered!');
    });
});

