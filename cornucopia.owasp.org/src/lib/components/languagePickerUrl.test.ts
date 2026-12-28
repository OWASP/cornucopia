import { describe, expect, it } from "vitest";
import {
    buildVersionLanguages,
    getVersionSwitchUrl,
    resolveVersionSwitchLanguage,
} from "./languagePickerUrl";

describe("languagePickerUrl", () => {
    const webappVersionLanguages = {
        "2.2": ["en", "es", "fr", "it", "nl", "no_nb", "pt_br", "pt_pt", "ru"],
        "3.0": ["en", "es", "fa", "fr", "hi", "it", "nl", "no_nb", "pt_br", "pt_pt", "ru", "uk"],
    };

    const mobileappVersionLanguages = {
        "1.1": ["en", "hi", "ru", "uk"],
        "2.0": ["en", "fa", "hi", "ru", "uk"],
    };

    it("builds a version-to-languages lookup map", () => {
        const result = buildVersionLanguages(["1.1", "2.0"], (v) =>
            v === "1.1" ? ["en", "hi"] : ["en", "fa", "hi"],
        );
        expect(result).toEqual({
            "1.1": ["en", "hi"],
            "2.0": ["en", "fa", "hi"],
        });
    });

    it("preserves currentLanguage when the target version supports that translation", () => {
        expect(getVersionSwitchUrl("webapp", "VE2", "2.2", "es", webappVersionLanguages)).toBe(
            "/edition/webapp/VE2/2.2/es",
        );
        expect(getVersionSwitchUrl("mobileapp", "PC2", "1.1", "hi", mobileappVersionLanguages)).toBe(
            "/edition/mobileapp/PC2/1.1/hi",
        );
    });

    it("falls back to en when the target version lacks currentLanguage", () => {
        expect(getVersionSwitchUrl("webapp", "VE2", "2.2", "fa", webappVersionLanguages)).toBe(
            "/edition/webapp/VE2/2.2/en",
        );
        expect(getVersionSwitchUrl("webapp", "VE2", "2.2", "hi", webappVersionLanguages)).toBe(
            "/edition/webapp/VE2/2.2/en",
        );
        expect(getVersionSwitchUrl("webapp", "VE2", "2.2", "uk", webappVersionLanguages)).toBe(
            "/edition/webapp/VE2/2.2/en",
        );
        expect(getVersionSwitchUrl("mobileapp", "PC2", "1.1", "fa", mobileappVersionLanguages)).toBe(
            "/edition/mobileapp/PC2/1.1/en",
        );
    });

    it("falls back to the first available language if en is absent, or keeps currentLanguage when map is omitted", () => {
        expect(resolveVersionSwitchLanguage("1.0", "fa", { "1.0": ["es", "fr"] })).toBe("es");
        expect(resolveVersionSwitchLanguage("2.2", "fa", undefined)).toBe("fa");
    });
});
