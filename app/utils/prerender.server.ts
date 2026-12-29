// Set by the `prerender` hook in react-router.config.ts while the build
// renders pages to static files.
export const PRERENDER_ENV_KEY = "DININGFM_PRERENDER";

function isPrerenderingOrDev(): boolean {
  return import.meta.env.DEV || process.env[PRERENDER_ENV_KEY] === "1";
}

// Called at the top of every loader that reads episodes.
//
// Each known page is prerendered at build time and served as a static file
// by the CDN, so a loader only runs at runtime for paths that were not
// prerendered: unknown episode ids, out of range page numbers and the like.
// The snapshot is not part of the deployed function, so those get a 404
// straight away.
export function assertPrerendering(notFoundMessage = "Not Found"): void {
  if (!isPrerenderingOrDev()) {
    throw new Response(notFoundMessage, { status: 404 });
  }
}
