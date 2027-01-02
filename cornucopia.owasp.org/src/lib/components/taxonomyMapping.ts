import capec39Ids from "$lib/capec39Ids.json";

export const ATTACKS_HEADING_TRANSLATION_KEY = "cards.mappings.h1.2";

const LOCAL_CAPEC_39_IDS = new Set<number>(capec39Ids);

const STRIDE_NAME_TO_CODE: Record<string, string> = {
    s: "S",
    spoofing: "S",
    t: "T",
    tampering: "T",
    r: "R",
    repudiation: "R",
    i: "I",
    "information disclosure": "I",
    d: "D",
    "denial of service": "D",
    e: "E",
    "elevation of privilege": "E",
};

export function getStrideLink(input: string | number): string {
    const code = STRIDE_NAME_TO_CODE[String(input).trim().toLowerCase()];
    return code ? `/taxonomy/stride/${code}` : "";
}

export function getCapecLink(input: string | number): string {
    const raw = String(input).trim();
    if (!/^\d+$/.test(raw)) return "";
    const id = Number(raw);
    return LOCAL_CAPEC_39_IDS.has(id)
        ? `/taxonomy/capec-3.9/${id}`
        : `https://capec.mitre.org/data/definitions/${id}.html`;
}

export function getTaxonomyLinkFunction(
    attribute: string,
): ((input: string | number) => string) | undefined {
    if (attribute === "stride") return getStrideLink;
    if (attribute === "capec") return getCapecLink;
    return undefined;
}

export interface TaxonomyDisplayMapping {
    attribute: string;
    label: string;
    values: string[];
}

const NON_DISPLAY = new Set([
    "id",
    "value",
    "url",
    "capec_map",
    "owasp_asvs",
    "owasp_dev_guide",
    "threat",
    "attack_vector",
]);

export function formatTaxonomyValue(value: unknown): string[] {
    if (value === undefined || value === null) return ["-"];
    if (Array.isArray(value)) return value.length ? value.map((item) => String(item)) : ["-"];
    return [String(value)];
}

const ASVS_SECTION_PATTERN = /^\d+\.\d+$/;

export function getAsvsOverviewSections(owaspAsvs: unknown): string[] {
    if (!Array.isArray(owaspAsvs)) return [];

    const sections: string[] = [];
    for (const entry of owaspAsvs) {
        const candidate = String(entry).trim().split("-")[0].split(".").slice(0, 2).join(".");
        if (ASVS_SECTION_PATTERN.test(candidate) && !sections.includes(candidate)) {
            sections.push(candidate);
        }
    }
    return sections;
}

export function getTaxonomyDisplayMappings(
    mappings: Record<string, unknown>,
    labels: Record<string, string>,
): TaxonomyDisplayMapping[] {
    return Object.keys(mappings)
        .filter((attribute) => !NON_DISPLAY.has(attribute) && !attribute.endsWith("_print"))
        .filter((attribute) => labels[attribute] !== undefined)
        .map((attribute) => ({
            attribute,
            label: labels[attribute] ? `${labels[attribute]}:` : "",
            values: formatTaxonomyValue(mappings[attribute]),
        }));
}
