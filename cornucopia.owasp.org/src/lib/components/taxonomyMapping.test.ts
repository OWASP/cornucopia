import { describe, expect, it } from "vitest";
import enCards from "../../../data/website/phrases/en/cards.json";
import ukCards from "../../../data/website/phrases/uk/cards.json";
import {
    ATTACKS_HEADING_TRANSLATION_KEY,
    formatTaxonomyValue,
    getAsvsOverviewSections,
    getCapecLink,
    getStrideLink,
    getTaxonomyDisplayMappings,
    getTaxonomyLinkFunction,
} from "./taxonomyMapping";

describe("Taxonomy mapping display data", () => {
    it("keeps webapp mapping labels and values", () => {
        expect(
            getTaxonomyDisplayMappings(
                {
                    id: "VE2",
                    stride: ["I"],
                    capec: [54, 113],
                    owasp_asvs: ["2.4.1"],
                    stride_print: ["Information Disclosure"],
                },
                {
                    stride: "STRIDE",
                    capec: "CAPEC",
                    owasp_asvs: "OWASP ASVS",
                    stride_print: "",
                },
            ),
        ).toEqual([
            { attribute: "stride", label: "STRIDE:", values: ["I"] },
            { attribute: "capec", label: "CAPEC:", values: ["54", "113"] },
        ]);
    });

    it("keeps mobileapp mapping labels and values", () => {
        expect(
            getTaxonomyDisplayMappings(
                {
                    id: "PC2",
                    owasp_masvs: ["PLATFORM-3"],
                    owasp_mastg: ["MASTG-TEST-0010"],
                    safecode: ["-"],
                },
                {
                    owasp_masvs: "OWASP MASVS",
                    owasp_mastg: "OWASP MASTG",
                    safecode: "SAFECode",
                },
            ),
        ).toEqual([
            { attribute: "owasp_masvs", label: "OWASP MASVS:", values: ["PLATFORM-3"] },
            { attribute: "owasp_mastg", label: "OWASP MASTG:", values: ["MASTG-TEST-0010"] },
            { attribute: "safecode", label: "SAFECode:", values: ["-"] },
        ]);
    });

    it("keeps companion mapping labels and values", () => {
        expect(
            getTaxonomyDisplayMappings(
                {
                    id: "LLM2",
                    stride: ["D"],
                    "phantom-b": ["M"],
                    owasp_asvs: ["2.3.2"],
                    "phantom-b_print": ["Missing security engineering"],
                },
                {
                    stride: "STRIDE",
                    "phantom-b": "Phantom B",
                    owasp_asvs: "ASVS",
                    "phantom-b_print": "",
                },
            ),
        ).toEqual([
            { attribute: "stride", label: "STRIDE:", values: ["D"] },
            { attribute: "phantom-b", label: "Phantom B:", values: ["M"] },
        ]);
    });

    it("returns a placeholder for empty array values", () => {
        expect(
            getTaxonomyDisplayMappings(
                {
                    stride: [],
                    cia: "",
                },
                {
                    stride: "STRIDE",
                    cia: "",
                },
            ),
        ).toEqual([
            { attribute: "stride", label: "STRIDE:", values: ["-"] },
            { attribute: "cia", label: "", values: [""] },
        ]);
        expect(formatTaxonomyValue(undefined)).toEqual(["-"]);
        expect(formatTaxonomyValue(null)).toEqual(["-"]);
        expect(formatTaxonomyValue("S")).toEqual(["S"]);
    });

    it("preserves trailing zero ASVS sections like 2.10 and ignores '-' placeholders", () => {
        expect(
            getAsvsOverviewSections(["2.10.4", "2.1.1", "2.10.1", "13.4.1-7"]),
        ).toEqual(["2.10", "2.1", "13.4"]);

        expect(getAsvsOverviewSections(["-"])).toEqual([]);
        expect(getAsvsOverviewSections([])).toEqual([]);
        expect(getAsvsOverviewSections(undefined)).toEqual([]);
    });

    it("resolves ATTACKS_HEADING_TRANSLATION_KEY against cards.json translations", () => {
        const resolveKey = (dict: Record<string, unknown>, key: string): unknown =>
            key.split(".").reduce<unknown>(
                (acc, part) => (acc && typeof acc === "object" ? (acc as Record<string, unknown>)[part] : undefined),
                dict,
            );

        expect(ATTACKS_HEADING_TRANSLATION_KEY).toBe("cards.mappings.h1.2");
        expect(resolveKey(enCards, ATTACKS_HEADING_TRANSLATION_KEY)).toBe("Attacks");
        expect(resolveKey(ukCards, ATTACKS_HEADING_TRANSLATION_KEY)).toBe("Атаки");
    });

    it("resolves STRIDE single-letter codes and full category names to /taxonomy/stride/<code>", () => {
        expect(getStrideLink("T")).toBe("/taxonomy/stride/T");
        expect(getStrideLink("Tampering")).toBe("/taxonomy/stride/T");
        expect(getStrideLink("Information Disclosure")).toBe("/taxonomy/stride/I");
        expect(getStrideLink("Spoofing")).toBe("/taxonomy/stride/S");
        expect(getStrideLink("Elevation of Privilege")).toBe("/taxonomy/stride/E");
        expect(getStrideLink("-")).toBe("");
    });

    it("links bundled CAPEC 3.9 IDs locally and falls back to MITRE CAPEC for non-bundled IDs", () => {
        expect(getCapecLink(153)).toBe("/taxonomy/capec-3.9/153");
        expect(getCapecLink("683")).toBe("https://capec.mitre.org/data/definitions/683.html");
        expect(getCapecLink(264)).toBe("https://capec.mitre.org/data/definitions/264.html");
        expect(getCapecLink("-")).toBe("");

        expect(getTaxonomyLinkFunction("stride")).toBe(getStrideLink);
        expect(getTaxonomyLinkFunction("capec")).toBe(getCapecLink);
        expect(getTaxonomyLinkFunction("cwe")).toBeUndefined();
    });
});
