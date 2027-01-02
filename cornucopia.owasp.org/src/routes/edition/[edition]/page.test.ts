import { describe, it, expect, beforeEach, afterEach } from "vitest";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import { DeckService } from "$lib/services/deckService";
import { DeckConfigService } from "$lib/services/deckConfigService";
import { load as loadEdition } from "./+page.server";
import { load as loadEditionCard } from "./[card]/+page.server";
import { load as loadEditionCardVersion } from "./[card]/[version]/+page.server";
import { load as loadEditionCardVersionLang } from "./[card]/[version]/[lang]/+page.server";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

describe("/edition/[edition] browsable guard and deck switcher target", () => {
    beforeEach(() => {
        DeckService.clear();
        DeckConfigService.clear();
    });

    afterEach(() => {
        DeckService.clear();
        DeckConfigService.clear();
    });

    it("loads browsable editions on /edition/[edition]", () => {
        const result = loadEdition({ params: { edition: "webapp" } } as never);

        expect(result.edition).toBe("webapp");
        expect(result.currentDeck?.edition).toBe("webapp");
        expect(result.browsableDecks.some((d) => d.edition === "dbd")).toBe(false);
    });

    it("throws 404 for external non-browsable decks (dbd) and omits dbd from supported editions across all /edition routes", () => {
        const calls: Array<() => unknown> = [
            () => loadEdition({ params: { edition: "dbd" } } as never),
            () => loadEditionCard({ params: { edition: "dbd", card: "SCO2" } } as never),
            () => loadEditionCardVersion({ params: { edition: "dbd", card: "SCO2", version: "1.0" } } as never),
            () =>
                loadEditionCardVersionLang({
                    params: { edition: "dbd", card: "SCO2", version: "1.0", lang: "en" },
                } as never),
        ];

        for (const call of calls) {
            let caught: unknown;
            try {
                call();
            } catch (err) {
                caught = err;
            }

            expect(caught).toMatchObject({ status: 404 });
            const message = (caught as { body?: { message?: string } })?.body?.message ?? "";
            expect(message).toContain("Edition not found.");
            expect(message).toContain("webapp");
            expect(message).not.toContain("dbd");
        }
    });

    it("navigates deck switcher buttons on /edition/[edition]/+page.svelte to /edition/[edition] instead of nonexistent /card/", () => {
        const svelteSource = fs.readFileSync(path.join(__dirname, "+page.svelte"), "utf8");

        expect(svelteSource).toContain("goto(resolve('/edition/[edition]', { edition: versionParam }))");
        expect(svelteSource).not.toContain("/card/${versionParam}");
    });
});
