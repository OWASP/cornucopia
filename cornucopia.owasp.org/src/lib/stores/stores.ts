import {rune} from "#lib/translations/rune.js";
import {useReadable, useWritable} from "#lib/stores/sharedStore.ts";

export const updateTranslation = (translation: unknown, fallbackTranslation: unknown) => useWritable('translation', rune(translation, fallbackTranslation).get());
export const readTranslation = () => useReadable<((name: string) => unknown) | null>('translation', null);

export const updateLang = (lang: string) => useWritable('lang', lang);
export const readLang = () => useWritable('lang', null);
