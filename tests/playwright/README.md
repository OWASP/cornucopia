# Playwright smoke tests for copi

Browser smoke tests for copi.owasp.org. They sit next to the existing Python smoke tests in `tests/scripts/` and run in the same CI workflow (`.github/workflows/smoke-tests.yaml`) against the same Dockerised copi instance.

The test creates a game, adds 3 players (each in its own browser context), starts the game, and plays the first round by dragging a card from each player's hand onto the table.

## Run locally

Start copi first (for example with Docker, the way CI does), then:

```bash
cd tests/playwright
npm ci
npx playwright install chromium
COPI_BASE_URL=http://localhost:4000 npm test
```

`COPI_BASE_URL` defaults to `http://localhost:4000`.

To record a video of a local run:

```bash
PLAYWRIGHT_VIDEO=on COPI_BASE_URL=https://copi.owasp.org npm test -- --headed
```

The video is saved under `test-results/`.

