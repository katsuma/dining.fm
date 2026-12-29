// provides type safety/inference
import type { Route } from "./+types/page";
import { useLoaderData, href } from "react-router";
import { type Episode } from "@prisma/client";

import prisma from "@/utils/prisma";
import { assertPrerendering } from "@/utils/prerender.server";
import { EPISODES_PER_PAGE } from "@/utils/pagination";
import { defaultTitle, defaultHost, buildMeta } from "@/utils/meta";
import { buildCacheHeaders, CACHE_CONTROL_SHORT } from "@/utils/cacheHeaders";
import { EpisodeCard } from "@/components/EpisodeCard";
import { Heading } from "@/components/Heading";
import { LinkButton } from "@/components/LinkButton";

// Cards that fit in the first viewport; the rest load their image lazily.
const eagerImageCount = 6;

export async function loader({ params }: Route.LoaderArgs) {
  assertPrerendering();

  const currentPage = Number(params.page);
  const slicedIndex = EPISODES_PER_PAGE * (currentPage - 1);

  const episodes = await prisma.episode.findMany({
    orderBy: [{ id: "desc" }],
    skip: slicedIndex,
    take: EPISODES_PER_PAGE,
    select: {
      id: true,
      title: true,
      description: true,
      publishedAt: true,
      imageUrl: true,
      enclosureUrl: true,
      duration: true,
    },
  });
  const episodeCount = await prisma.episode.count();
  return { currentPage, episodes, episodeCount };
}

export function headers({ loaderHeaders, errorHeaders }: Route.HeadersArgs) {
  return buildCacheHeaders({
    cacheControl: CACHE_CONTROL_SHORT,
    tags: ["diningfm", "episodes"],
    loaderHeaders,
    errorHeaders,
  });
}

export function meta({ loaderData }: Route.MetaArgs) {
  if (!loaderData) {
    return buildMeta([]);
  }

  const maxPage = Math.ceil(loaderData.episodeCount / EPISODES_PER_PAGE);
  const title = `最新エピソード (${loaderData.currentPage}/${maxPage}) | ${defaultTitle}`;

  return buildMeta([
    { title },

    {
      property: "og:url",
      content: `${defaultHost}/episodes/page/${loaderData.currentPage}`,
    },
    { property: "og:title", content: title },

    {
      property: "twitter:url",
      content: `${defaultHost}/episodes/page/${loaderData.currentPage}`,
    },
    { property: "twitter:title", content: title },
  ]);
}

function EpisodesPage() {
  const { currentPage, episodes, episodeCount } = useLoaderData();

  const maxPage = Math.ceil(episodeCount / EPISODES_PER_PAGE);

  return (
    <div className="container">
      <section className="mb-8">
        <Heading
          title={`最新エピソード (${currentPage}/${maxPage})`}
          dotClassName="bg-orange"
        />
        <div className="flex flex-col gap-3">
          {episodes.map((episode: Episode, index: number) => (
            <EpisodeCard
              episode={episode}
              imageLoading={index < eagerImageCount ? "eager" : "lazy"}
              key={episode.id}
            />
          ))}
        </div>
      </section>
      <section className="flex justify-center space-x-4 mt-6 mb-10">
        {currentPage - 1 > 0 && (
          <LinkButton to={href("/episodes/page/:page", { page: String(currentPage - 1) })}>
            « 前へ
          </LinkButton>
        )}
        {currentPage + 1 <= maxPage && (
          <LinkButton to={href("/episodes/page/:page", { page: String(currentPage + 1) })}>
            次へ »
          </LinkButton>
        )}
      </section>
    </div>
  );
}

export default EpisodesPage;
