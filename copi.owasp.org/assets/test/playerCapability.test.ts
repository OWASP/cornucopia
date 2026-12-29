import { beforeEach, describe, expect, it, vi } from 'vitest';
import { loadApp } from './appHarness';

type CapabilityHook = {
  ExchangePlayerCapability: {
    el?: HTMLElement;
    mounted: () => void;
    updated?: () => void;
    handleEvent?: (
      event: string,
      callback: (payload: { capability: unknown }) => void
    ) => void;
  };
};

const mountCapabilityHook = (
  hooks: CapabilityHook,
  capability: unknown,
  el?: HTMLElement
) => {
  const hookContext = {
    el,
    handleEvent: (
      _event: string,
      callback: (payload: { capability: unknown }) => void
    ) => callback({ capability })
  };

  hooks.ExchangePlayerCapability.mounted.call(hookContext);
  return hookContext;
};

const renderJoinForm = () => {
  const container = document.createElement('div');
  container.id = 'player-capability-exchange';
  container.innerHTML = `
    <form id="player-form">
      <button type="submit" phx-disable-with="Joining...">Join game</button>
    </form>
  `;
  document.body.appendChild(container);
  const button = container.querySelector('button[type="submit"]') as HTMLButtonElement;
  return { container, button };
};

describe('player capability exchange error handling', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    document.body.innerHTML = '';
    document.head.innerHTML = '';
  });

  it('handles a rejected capability exchange without navigating', async () => {
    const assign = vi.fn();
    vi.stubGlobal(
      'location',
      { host: 'localhost:3000', assign } as unknown as Location
    );

    const { config } = await loadApp();
    const hooks = config.hooks as CapabilityHook;
    const fetchMock = vi.fn().mockResolvedValue({ ok: false });
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', fetchMock);

    mountCapabilityHook(hooks, 'signed-player-capability');

    await vi.waitFor(() => expect(warnSpy).toHaveBeenCalled());

    expect(fetchMock).toHaveBeenCalledOnce();
    expect(assign).not.toHaveBeenCalled();
  });

  it('rejects an invalid redirect returned by the exchange endpoint', async () => {
    const assign = vi.fn();
    vi.stubGlobal(
      'location',
      { host: 'localhost:3000', assign } as unknown as Location
    );

    const { config } = await loadApp();
    const hooks = config.hooks as CapabilityHook;
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        json: vi.fn().mockResolvedValue({ redirect_to: 'https://example.org' })
      })
    );

    mountCapabilityHook(hooks, 'signed-player-capability');

    await vi.waitFor(() => expect(warnSpy).toHaveBeenCalled());
    expect(assign).not.toHaveBeenCalled();
  });

  it.each([['empty', ''], ['non-string', undefined]])(
    'ignores a %s capability',
    async (_description, capability) => {
      vi.stubGlobal('location', { host: 'localhost:3000' } as Location);

      const { config } = await loadApp();
      const hooks = config.hooks as CapabilityHook;
      const fetchMock = vi.fn();
      vi.stubGlobal('fetch', fetchMock);

      mountCapabilityHook(hooks, capability);

      await Promise.resolve();
      expect(fetchMock).not.toHaveBeenCalled();
    }
  );

  it('does not exchange a capability when the CSRF token is missing', async () => {
    vi.stubGlobal('location', { host: 'localhost:3000' } as Location);

    const { config } = await loadApp();
    const hooks = config.hooks as CapabilityHook;
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    document.querySelector('meta[name="csrf-token"]')?.remove();

    mountCapabilityHook(hooks, 'signed-player-capability');

    await Promise.resolve();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('keeps the submit button disabled with phx-disable-with text during and after a successful exchange', async () => {
    const assign = vi.fn();
    vi.stubGlobal(
      'location',
      { host: 'localhost:3000', assign } as unknown as Location
    );

    const { config } = await loadApp();
    const hooks = config.hooks as CapabilityHook;
    const { container, button } = renderJoinForm();

    let resolveFetch!: (value: unknown) => void;
    const fetchPromise = new Promise((resolve) => {
      resolveFetch = resolve;
    });
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(fetchPromise));

    const hookContext = mountCapabilityHook(hooks, 'signed-player-capability', container);

    expect(button.disabled).toBe(true);
    expect(button.textContent).toBe('Joining...');

    // Simulate a LiveView DOM patch re-enabling the button while exchange is in flight
    button.disabled = false;
    button.textContent = 'Join game';
    hooks.ExchangePlayerCapability.updated?.call(hookContext);
    expect(button.disabled).toBe(true);
    expect(button.textContent).toBe('Joining...');

    resolveFetch({
      ok: true,
      json: vi.fn().mockResolvedValue({ redirect_to: '/games/test-game' })
    });

    await vi.waitFor(() => expect(assign).toHaveBeenCalledWith('/games/test-game'));
    expect(button.disabled).toBe(true);
    expect(button.textContent).toBe('Joining...');
  });

  it('re-enables the submit button and restores its label when exchange fails', async () => {
    const assign = vi.fn();
    vi.stubGlobal(
      'location',
      { host: 'localhost:3000', assign } as unknown as Location
    );

    const { config } = await loadApp();
    const hooks = config.hooks as CapabilityHook;
    const { container, button } = renderJoinForm();
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false }));

    mountCapabilityHook(hooks, 'signed-player-capability', container);

    expect(button.disabled).toBe(true);
    expect(button.textContent).toBe('Joining...');

    await vi.waitFor(() => expect(warnSpy).toHaveBeenCalled());
    await vi.waitFor(() => expect(button.disabled).toBe(false));
    expect(button.textContent).toBe('Join game');
    expect(assign).not.toHaveBeenCalled();
  });

  it('re-enables the live submit button if it is replaced during a failed exchange', async () => {
    const assign = vi.fn();
    vi.stubGlobal(
      'location',
      { host: 'localhost:3000', assign } as unknown as Location
    );

    const { config } = await loadApp();
    const hooks = config.hooks as CapabilityHook;
    const { container, button: oldButton } = renderJoinForm();
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => undefined);

    let resolveFetch!: (value: unknown) => void;
    const fetchPromise = new Promise((resolve) => {
      resolveFetch = resolve;
    });
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(fetchPromise));

    mountCapabilityHook(hooks, 'signed-player-capability', container);

    expect(oldButton.disabled).toBe(true);
    expect(oldButton.textContent).toBe('Joining...');

    const liveButton = document.createElement('button');
    liveButton.type = 'submit';
    liveButton.setAttribute('phx-disable-with', 'Joining...');
    liveButton.disabled = true;
    liveButton.textContent = 'Joining...';
    oldButton.replaceWith(liveButton);

    resolveFetch({ ok: false });

    await vi.waitFor(() => expect(warnSpy).toHaveBeenCalled());
    await vi.waitFor(() => expect(liveButton.disabled).toBe(false));
    expect(liveButton.textContent).toBe('Join game');
    expect(assign).not.toHaveBeenCalled();
  });
});
