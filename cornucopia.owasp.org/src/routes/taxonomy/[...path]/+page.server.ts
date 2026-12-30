import { error } from "@sveltejs/kit";
import { FileSystemHelper } from "$lib/filesystem/fileSystemHelper.js";
import path from "path";
import type { PageMetadata } from "$lib/types/metadata.js";

/** @type {import('./$types').PageServerLoad} */
export async function load({ url, params }) {
  const lang = 'en';
  const normalizedPathname = url.pathname.replace(/\/+$/, '') || '/taxonomy';
  const [categories, content] = FileSystemHelper.getDataByRoute(normalizedPathname, lang);

  if (categories.length === 0 && content === '') {
    throw error(404, 'Taxonomy page not found');
  }

  let route = normalizedPathname;
  if (!route.includes(`taxonomy/${lang}`)) route = route.replace(/taxonomy\/?/, `taxonomy/${lang}/`);

  // @ts-expect-error: type override required
  const baseDataPath = path.join(FileSystemHelper.root, "data");
  // @ts-expect-error: type override required
  const resolvedFullPath = FileSystemHelper.resolveCaseInsensitivePath(baseDataPath, route);
  // @ts-expect-error: type override required
  const truePath = path.relative(FileSystemHelper.root, resolvedFullPath).replace(/\\/g, '/');

  const pageTitle = FileSystemHelper.getCurrentPageNameByRoute(normalizedPathname);
  const cleanParamPath = params.path.replace(/^\/+|\/+$/g, '');
  const encodedPath = cleanParamPath.split("/").filter(Boolean).map(encodeURIComponent).join("/");

  const metadata: PageMetadata = {
      title: `${pageTitle} | OWASP Cornucopia Taxonomy`,
      description: pageTitle,
      keywords: 'OWASP, Cornucopia, taxonomy, threat modeling, requirements',
      canonicalUrl: encodedPath
          ? `https://cornucopia.owasp.org/taxonomy/${encodedPath}`
          : 'https://cornucopia.owasp.org/taxonomy',
      type: 'website',
  };

  return {
    metadata,
    categories,
    content,
    path: normalizedPathname,
    truePath,
    title: pageTitle,
    timestamp: new Date().toUTCString(),
  };
}
