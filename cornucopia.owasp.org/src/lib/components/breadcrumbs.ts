import { Text } from '$lib/utils/text';

export function parseBreadcrumbParts(pathname: string): string[] {
    const trimmed = pathname.replace(/\/+$/, '');
    return trimmed === '' ? [''] : trimmed.split('/');
}

export function generateBreadcrumbHref(parts: string[], index: number): string {
    if (index <= 0) {
        return '/';
    }
    return parts.slice(0, index + 1).join('/');
}

export function generateBreadcrumbName(part: string, index: number): string {
    if (index === 0 || part === '') {
        return 'Home';
    }
    return Text.FormatPlain(part);
}

export function isCardCodeCrumb(parts: string[], index: number): boolean {
    return parts[index - 1] === 'cards' || (parts[1] === 'edition' && index === 3);
}
