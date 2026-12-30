import { describe, it, expect } from "vitest";
import { render } from "svelte/server";
import SuitToggle from "./suitToggle.svelte";

const html = (expanded: boolean) =>
    render(SuitToggle, { props: { name: "AUTHENTICATION", expanded, ontoggle: () => {} } }).body;

describe("suitToggle", () => {
    it("renders the suit as a button inside the heading, so it can be used with the keyboard", () => {
        expect(html(false)).toMatch(/<h3[^>]*>\s*<button type="button"[^>]*>.*AUTHENTICATION<\/button>\s*<\/h3>/s);
    });

    it("tells assistive technology whether the suit is open", () => {
        expect(html(false)).toContain('aria-expanded="false"');
        expect(html(true)).toContain('aria-expanded="true"');
    });
});
