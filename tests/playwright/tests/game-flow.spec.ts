import { test, expect, type Browser, type Page } from '@playwright/test';

async function waitForLiveView(page: Page): Promise<void> {
  await page
    .locator('[data-phx-main].phx-connected')
    .waitFor({ state: 'attached', timeout: 15_000 });
}

function trackErrors(page: Page, errors: string[]): void {
  page.on('pageerror', (err) => errors.push(`pageerror: ${err.message}`));
  page.on('console', (msg) => {
    if (msg.type() === 'error') errors.push(`console.error: ${msg.text()}`);
  });
}

async function joinAsPlayer(
  browser: Browser,
  gameUrl: string,
  name: string,
  errors: string[],
): Promise<Page> {
  const context = await browser.newContext();

  try {
    context.on('page', (p) => trackErrors(p, errors));
    const page = await context.newPage();
    await page.goto(gameUrl);
    await waitForLiveView(page);
    const [joinPage] = await Promise.all([
      context.waitForEvent('page'),
      page.getByRole('button', { name: 'Join this game as a player' }).click(),
    ]);
    await waitForLiveView(joinPage);
    await joinPage.getByLabel('Player Name').fill(name);
    await expect(joinPage.getByLabel('Player Name')).toHaveValue(name);
    await joinPage.getByRole('button', { name: 'Join game' }).click();
    await expect(joinPage.getByText(`Hi ${name}, waiting for the game to start`)).toBeVisible();
    return joinPage;
  } catch (err) {
    await context.close();
    throw err;
  }
}

async function playFirstCard(page: Page): Promise<void> {
  const card = page.locator('#hand [data-dealtcard]').first();
  await expect(card).toBeVisible();
  await card.dragTo(page.locator('#table'));
  await expect(page.getByText('Your Card', { exact: true })).toBeVisible();
}

test('create a game, add 3 players, start it and play the first round', async ({
  page,
  browser,
}) => {
  const errors: string[] = [];
  trackErrors(page, errors);
  const gameName = `Playwright smoke test ${Date.now()}`;

  await page.goto('/games');
  await waitForLiveView(page);
  const gameNameInput = page.locator('#game-form input[name="game[name]"]');
  await gameNameInput.fill(gameName);
  await expect(gameNameInput).toHaveValue(gameName);
  await expect(page.locator('#game-form')).not.toHaveClass(/phx-change-loading/);
  const createButton = page.getByRole('button', { name: 'Create the game' });
  await expect(async () => {
    if (await createButton.isVisible()) {
      await waitForLiveView(page);
      await createButton.click();
    }
    await page.waitForURL(/\/games\/[A-Z0-9]+$/, { timeout: 5_000 });
  }).toPass({ timeout: 30_000 });
  const gameUrl = page.url();
  await expect(
    page.getByText("You'll be able to start the game once at least 3 players have joined."),
  ).toBeVisible();

  const players: Page[] = [];

  try {
    for (const name of ['Smoke Player One', 'Smoke Player Two', 'Smoke Player Three']) {
      players.push(await joinAsPlayer(browser, gameUrl, name, errors));
    }

    await waitForLiveView(page);
    const startButton = page.getByRole('button', { name: 'Start Game' });
    await expect(startButton).toBeVisible();
    await expect(async () => {
      if (await startButton.isVisible()) {
        await waitForLiveView(page);
        await startButton.click();
      }
      await expect(page.getByText(/Round\s+1/)).toBeVisible({ timeout: 5_000 });
    }).toPass({ timeout: 30_000 });

    for (const playerPage of players) {
      await waitForLiveView(playerPage);
      await expect(playerPage.getByText('Your cards')).toBeVisible();
      await playFirstCard(playerPage);
    }

    await expect(page.getByText(/Waiting for Smoke Player .* to play their card/)).toHaveCount(0);
    await expect(page.locator('#table .card-player .card')).toHaveCount(3);
  } finally {
    await Promise.all(players.map((p) => p.context().close()));
  }

  expect(errors).toEqual([]);
});

