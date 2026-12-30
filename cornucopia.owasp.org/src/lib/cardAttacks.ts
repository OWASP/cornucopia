import attacks from '$lib/attacks.json';

export type Attack = {
    name: string;
    url: string;
};

export type AttackHref = '/taxonomy/attacks' | `/taxonomy/attacks/${string}`;

export function getAttackHref(attackUrl: string): AttackHref {
    const slug = attackUrl.replace(/^(?:\.\.\/attacks\/|\/)+/, '').replace(/\/+$/, '');
    return slug ? `/taxonomy/attacks/${slug}` : '/taxonomy/attacks';
}

export function GetCardAttacks(card: string): Attack[] {
    const result: Attack[] = [];

    for (const attack of attacks.list) {
        if (attack.cards.includes(card)) {
            result.push({ name: attack.name, url: attack.url });
        }
    }

    return result;
}
