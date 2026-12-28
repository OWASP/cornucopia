import type { Card } from '../../domain/card/card';

export function getCardBrowserUrl(
    card: Pick<Card, 'url'> | undefined,
    hash: '#card' | '#card-face' = '#card'
): string {
    if (!card?.url) return '';
    return `${card.url.replace(/\/+$/, '')}${hash}`;
}
