import { error, json, type RequestHandler } from '@sveltejs/kit';
import { DeckService } from '$lib/services/deckService';

interface MobileMappingApiOptions {
    component: 'mastg' | 'maswe';
    dataLoader: (edition: string, version: string) => object | null | undefined;
    missingDataMessage: string;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function createMobileMappingHandler({
    component,
    dataLoader,
    missingDataMessage
}: MobileMappingApiOptions): RequestHandler {
    return ({ params }) => {
        const edition = params.edition;
        const version = params.version;

        if (!edition || !DeckService.hasEdition(edition) || edition !== 'mobileapp') {
            throw error(404, 'Edition not found. Only mobileapp is supported.');
        }

        if (!version || !DeckService.hasVersion(edition, version) || version !== '2.0') {
            throw error(404, 'Version not found for edition mobileapp. Only 2.0 is supported.');
        }

        const data = dataLoader(edition, version);

        if (!isPlainObject(data)) {
            throw error(500, missingDataMessage);
        }

        const { meta: rawMeta, ...restData } = data;

        if (Object.keys(restData).length === 0) {
            throw error(500, missingDataMessage);
        }

        const existingMeta = isPlainObject(rawMeta) ? rawMeta : {};

        return json({
            meta: {
                ...existingMeta,
                edition,
                component,
                language: 'ALL',
                version
            },
            ...restData
        });
    };
}
