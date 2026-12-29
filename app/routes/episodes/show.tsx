import type { Route } from "./+types/show";

import { Link, href, useLoaderData } from "react-router";
import { IoCalendarOutline } from "react-icons/io5";
import { FaRegClock } from "react-icons/fa";
import sanitizeHtml from "sanitize-html";

import { LinkButton } from "@/components/LinkButton";
import { LabelBadge } from "@/components/LabelBadge";
import { proseStyles } from "@/components/Paragraph";
import { EpisodeCard } from "@/components/EpisodeCard";
import { Heading } from "@/components/Heading";
import { Duration } from "@/utils/Duration";
import {
  defaultTitle,
  defaultDescription,
  defaultHost,
  buildMeta,
} from "@/utils/meta";
import { findEpisode, findRelatedEpisodes } from "@/data/episodes.server";
import { assertPrerendering } from "@/utils/prerender.server";
import { buildCacheHeaders, CACHE_CONTROL_LONG } from "@/utils/cacheHeaders";
import { PublishedDate } from "@/utils/PublishedDate";
import { EpisodePlayer } from "./components/EpisodePlayer";
import { Paragraph } from "@/components/Paragraph";

const NOT_FOUND_MESSAGE = "指定したエピソードは見つかりませんでした";

function stripChapterAndLinkSections(html: string): string {
  return html.replace(
    /<p[^>]*>\s*■\s*(?:チャプター|参考リンク|関連リンク)\s*<\/p>\s*(?:<p[^>]*>\s*<br\s*\/?\s*>\s*<\/p>\s*)*(?:<ul[\s\S]*?<\/ul>\s*(?:<p[^>]*>\s*<br\s*\/?\s*>\s*<\/p>\s*)*)+/gi,
    ""
  );
}

function toPlainText(html: string): string {
  const withoutSections = stripChapterAndLinkSections(html);
  const withBreaks = withoutSections
    .replace(/<br\s*\/?>/gi, " ")
    .replace(/<\/(p|li|div)>/gi, " ");

  return sanitizeHtml(withBreaks, {
    allowedTags: [],
    allowedAttributes: {},
  })
    .replace(/\s+/g, " ")
    .trim();
}

export async function loader({ params }: Route.LoaderArgs) {
  const episodeId = Number(params.id);

  if (isNaN(episodeId)) {
    throw new Response(NOT_FOUND_MESSAGE, { status: 404 });
  }

  assertPrerendering(NOT_FOUND_MESSAGE);

  const episode = findEpisode(episodeId);

  if (!episode) {
    throw new Response(NOT_FOUND_MESSAGE, { status: 404 });
  }

  const sanitizedDescription = episode.description
    ? sanitizeHtml(episode.description)
    : "";

  // Computed from the embeddings when the snapshot was made. Only what the
  // cards show goes into the page data.
  const relatedEpisodes = findRelatedEpisodes(episodeId).map(
    ({ id, title, publishedAt, duration, imageUrl }) => ({
      id,
      title,
      publishedAt,
      duration,
      imageUrl,
    })
  );

  return { episode, sanitizedDescription, relatedEpisodes };
}

export function headers({ loaderHeaders, errorHeaders }: Route.HeadersArgs) {
  return buildCacheHeaders({
    cacheControl: CACHE_CONTROL_LONG,
    tags: ["diningfm", "episodes"],
    loaderHeaders,
    errorHeaders,
  });
}

export function meta({ loaderData }: Route.MetaArgs) {
  if (!loaderData) {
    return buildMeta([]);
  }

  const title = `${loaderData.episode.id}. ${loaderData.episode.title} | ${defaultTitle}`;
  const description =
    toPlainText(loaderData.episode.description ?? "") || defaultDescription;
  const url = `${defaultHost}/episodes/${loaderData.episode.id}`;
  const imageUrl =
    loaderData.episode.imageUrl || `${defaultHost}/opengraph-image.png`;

  return buildMeta([
    { title },
    { name: "description", content: description },

    { property: "og:url", content: url },
    { property: "og:title", content: title },
    { property: "og:description", content: description },
    { property: "og:image", content: imageUrl },

    { property: "twitter:url", content: url },
    { property: "twitter:title", content: title },
    { property: "twitter:description", content: description },
    { property: "twitter:image", content: imageUrl },
  ]);
}

function EpisodeDetail() {
  const { episode, sanitizedDescription, relatedEpisodes } =
    useLoaderData<typeof loader>();

  const jsonLd = {
    "@context": "https://schema.org",
    "@type": "Article",
    author: [
      {
        "@type": "Person",
        name: "Ryo Katsuma",
        url: "https://katsuma.tv",
      },
      {
        "@type": "Person",
        name: "Yoko Daikoku",
      },
    ],
    dateModified: episode.publishedAt.toISOString(),
    datePublished: episode.publishedAt.toISOString(),
    headline: episode.title,
    image: episode.imageUrl,
  };

  return (
    <div className="container">
      <section className="mb-8">
        <h2 className="font-heading text-[22px] font-bold tracking-[-0.66px] text-black-primary leading-snug mb-2">
          <span className="font-numeric">{episode.id}.</span> {episode.title}
        </h2>
        <div className="h-[5px] rounded-full bg-orange border border-black mb-4" />
        <div className="flex items-center space-x-4">
          <p className="flex items-center gap-1 font-numeric text-[14px] text-black tracking-[-0.42px]">
            <IoCalendarOutline className="size-4" aria-hidden="true" />
            {PublishedDate.parse(episode.publishedAt.toISOString())}
          </p>
          <p className="flex items-center gap-1 font-numeric text-[14px] text-black tracking-[-0.42px]">
            <FaRegClock className="size-4" aria-hidden="true" />
            {Duration.parse(episode.duration)}
          </p>
        </div>
      </section>

      <EpisodePlayer episode={episode} />

      <section className="relative mb-10">
        <LabelBadge text="EP" />
        <div className="bg-white border-2 border-black rounded-(--card-radius) shadow-(--card-shadow) p-6 pt-8">
          <EpisodeDescription sanitizedDescription={sanitizedDescription} />
          <hr className="border-t border-gray-300 border-dashed my-6" />
          <Paragraph>
            感想はX(Twitter)のハッシュタグ
            <Link to="https://twitter.com/search?q=%23diningfm&src=typed_query&f=top">
              #diningfm
            </Link>{" "}
            や<Link to="https://twitter.com/diningfm">@diningfm</Link>{" "}
            へのリプライ、
            <Link to={href("/letter")}>GoogleForm</Link>
            でのお便りなどからお待ちしています📮
          </Paragraph>
        </div>
      </section>

      {relatedEpisodes.length > 0 && (
        <section className="mb-8">
          <Heading title="関連エピソード" dotClassName="bg-orange" />
          <div className="flex flex-col gap-3">
            {relatedEpisodes.map((episode) => (
              <EpisodeCard episode={episode} key={episode.id} />
            ))}
          </div>
        </section>
      )}

      <section className="flex justify-center my-10">
        <LinkButton to={href("/episodes/page/:page", { page: "1" })}>一覧へ戻る</LinkButton>
      </section>

      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }}
      />
    </div>
  );
}
function EpisodeDescription({
  sanitizedDescription,
}: {
  sanitizedDescription: string;
}) {
  return (
    <div
      className={`${proseStyles} break-all [&_p]:mb-4 [&_p:empty]:hidden [&_p:has(>br:only-child)]:hidden [&_p:has(+ul)]:mb-0 [&_ul]:list-disc [&_ul]:pl-4 [&_ul]:ml-3 [&_ul_li]:mb-2`}
      dangerouslySetInnerHTML={{ __html: sanitizedDescription }}
    />
  );
}

export default EpisodeDetail;
