import { expect, it, vi } from 'vitest';
import { render } from 'svelte/server';
import type { Card } from '$domain/card/card';

vi.mock('$lib/components/renderers/renderers', () => ({ renderersForGeneralUse: {} }));

import Explanation from './explanation.svelte';

it('shows email addresses as readable text', () => {
    const card = { language: 'en', summary: 'Send it to attacker@example.com' } as Card;
    const { body } = render(Explanation, { props: { card } });

    expect(body).toContain('href="mailto:attacker@example.com"');
    expect(body).not.toContain('&amp;#');
});
