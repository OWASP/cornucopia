export type LanguagesByVersion = Record<string, string[]>;

export function buildVersionLanguages(
    versions: string[],
    getLanguages: (version: string) => string[],
): LanguagesByVersion {
    return Object.fromEntries(versions.map((version) => [version, getLanguages(version)]));
}

export function resolveVersionSwitchLanguage(
    selectedVersion: string,
    currentLanguage: string,
    languagesByVersion?: LanguagesByVersion,
): string {
    const supported = languagesByVersion?.[selectedVersion];
    if (!supported || supported.length === 0 || supported.includes(currentLanguage)) {
        return currentLanguage;
    }
    return supported.includes("en") ? "en" : supported[0];
}

export function getVersionSwitchUrl(
    edition: string,
    cardId: string,
    selectedVersion: string,
    currentLanguage: string,
    languagesByVersion?: LanguagesByVersion,
): string {
    const targetLanguage = resolveVersionSwitchLanguage(
        selectedVersion,
        currentLanguage,
        languagesByVersion,
    );
    return `/edition/${edition}/${cardId}/${selectedVersion}/${targetLanguage}`;
}
