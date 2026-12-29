import type { Config } from "@react-router/dev/config";

import { loadSnapshot } from "./app/data/snapshot";
import { EPISODES_PER_PAGE } from "./app/utils/pagination";
import { SP_CONTENT_IDS } from "./app/routes/sp/content";
import { PRERENDER_ENV_KEY } from "./app/utils/prerender.server";

// Every page that shows episodes is rendered to static HTML (plus the
// `.data` file used by client side navigation) at build time from the
// episode snapshot, so neither the build nor the deployed site reads the
// database. See app/data/snapshot.ts for which snapshot is used, and
// scripts/release for how production is built and deployed.
function buildPrerenderPaths(): string[] {
  // Throws for a production build without a full snapshot, which fails the
  // build.
  const { episodes, kind } = loadSnapshot();
  console.log(
    `Prerendering from the ${kind} snapshot: ${episodes.length} episodes, newest ${episodes[0].id}`
  );
  const pageCount = Math.ceil(episodes.length / EPISODES_PER_PAGE);

  return [
    "/",
    "/podcasting-guide",
    "/sitemap.xml",
    ...Array.from({ length: pageCount }, (_, i) => `/episodes/page/${i + 1}`),
    ...episodes.map((episode) => `/episodes/${episode.id}`),
    ...SP_CONTENT_IDS.map((id) => `/sp/${id}`),
  ];
}

export default {
  ssr: true,
  prerender: {
    paths() {
      // Lets the route loaders know they are running at build time; at
      // runtime they answer 404 for anything that was not prerendered.
      process.env[PRERENDER_ENV_KEY] = "1";
      return buildPrerenderPaths();
    },
    concurrency: 8,
  },
} satisfies Config;
