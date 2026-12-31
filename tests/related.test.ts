import { describe, expect, it } from "vitest";

import {
  RELATED_EPISODE_COUNT,
  mentionedEpisodeIds,
  relatedEpisodeIds,
  type RelatedInput,
} from "../scripts/related.ts";

const url = (id: number) => `https://dining.fm/episodes/${id}`;
const links = (...ids: number[]) =>
  ids.map((id) => `<a href="${url(id)}">${url(id)}</a>`).join(" ");

// Episodes 1..count, `far` from each other except for the given pairs.
function episodes(
  count: number,
  {
    titles = {},
    descriptions = {},
    pairs = [],
    far = 0.6,
  }: {
    titles?: Record<number, string>;
    descriptions?: Record<number, string>;
    pairs?: [number, number, number][];
    far?: number;
  } = {}
): RelatedInput[] {
  const ids = Array.from({ length: count }, (_, i) => i + 1);
  const all = ids.map((id) => ({
    id,
    title: titles[id] ?? `Episode ${id}`,
    description: descriptions[id] ?? "<p>description</p>",
    distances: Object.fromEntries(
      ids.filter((other) => other !== id).map((other) => [other, far])
    ) as Record<string, number>,
  }));
  for (const [a, b, distance] of pairs) {
    all[a - 1].distances[b] = distance;
    all[b - 1].distances[a] = distance;
  }
  return all;
}

describe("mentionedEpisodeIds", () => {
  it("returns each episode once, in the order written", () => {
    expect(mentionedEpisodeIds(links(41, 7, 41))).toEqual([41, 7]);
  });

  it("ignores invisible characters around the URL", () => {
    expect(
      mentionedEpisodeIds(
        `<a href="${url(187)}\u2060">\u2060${url(187)}\u2060</a> ${url(12)}%E2%81%A0`
      )
    ).toEqual([187, 12]);
  });

  it("ignores other pages and other sites", () => {
    expect(
      mentionedEpisodeIds(
        "https://dining.fm/episodes/page/2 https://dining.fm/sp " +
          "https://example.com/episodes/3 https://notdining.fm/episodes/4"
      )
    ).toEqual([]);
  });
});

describe("relatedEpisodeIds", () => {
  it("puts mentioned episodes first, then the nearest ones", () => {
    const related = relatedEpisodeIds(
      episodes(60, {
        descriptions: { 10: links(30, 20) },
        pairs: [
          [10, 40, 0.3],
          [10, 50, 0.2],
        ],
      })
    );
    expect(related.get(10)).toEqual([30, 20, 50, 40]);
  });

  it("lists an episode once when it is both mentioned and near", () => {
    const related = relatedEpisodeIds(
      episodes(60, {
        descriptions: { 10: links(20), 20: links(10) },
        pairs: [[10, 20, 0.2]],
      })
    );
    expect(related.get(10)).toEqual([20]);
    expect(related.get(20)).toEqual([10]);
  });

  it("ignores the episode itself and episodes that do not exist", () => {
    const related = relatedEpisodeIds(
      episodes(60, { descriptions: { 10: links(10, 999, 20) } })
    );
    expect(related.get(10)).toEqual([20]);
  });

  it("shows an episode on the pages of those it mentions, newest first", () => {
    const related = relatedEpisodeIds(
      episodes(60, {
        descriptions: { 20: links(10), 30: links(10) },
        pairs: [[10, 5, 0.2]],
      })
    );
    expect(related.get(10)).toEqual([30, 20, 5]);
  });

  it("shows every mention of a round-up, but not the round-up in return", () => {
    const mentioned = [1, 2, 3, 4, 5, 6, 7];
    const related = relatedEpisodeIds(
      episodes(60, {
        descriptions: { 60: links(...mentioned) },
        pairs: [[60, 50, 0.2]],
      })
    );
    expect(related.get(60)).toEqual(mentioned);
    for (const id of mentioned) expect(related.get(id)).toEqual([]);
  });

  it("limits the nearest episodes, and shows none when nothing is near", () => {
    const related = relatedEpisodeIds(
      episodes(60, {
        pairs: [11, 12, 13, 14, 15, 16].map((id) => [10, id, 0.2]),
      })
    );
    expect(related.get(10)).toHaveLength(RELATED_EPISODE_COUNT);
    expect(related.get(40)).toEqual([]);
  });

  it("does not list an episode that is equally near to everything", () => {
    const hub = Array.from({ length: 59 }, (_, i): [number, number, number] => [
      60,
      i + 1,
      0.3,
    ]);
    const related = relatedEpisodeIds(
      episodes(60, { pairs: [...hub, [1, 2, 0.3]] })
    );
    // The same distance counts between 1 and 2, but not to the hub.
    expect(related.get(1)).toEqual([2]);
    expect(related.get(60)).toEqual([]);
  });

  it("lists episodes that share rare words, unless far by embedding", () => {
    const related = relatedEpisodeIds(
      episodes(60, {
        titles: { 10: "サロショに行こう", 20: "サロショ反省会" },
        descriptions: { 30: "<p>サロショで買ったもの</p>" },
        pairs: [[10, 30, 0.9]],
      })
    );
    expect(related.get(10)).toEqual([20]);
    expect(related.get(20)).toContain(30);
  });

  it("keeps the words right after a URL", () => {
    const site = "https://example.com/";
    const related = relatedEpisodeIds(
      episodes(60, {
        descriptions: {
          10: `<a href="${site}">${site}</a><p>サロショ</p>`,
          20: `<p>${site}サロショ</p>`,
          30: "<p>サロショ</p>",
        },
      })
    );
    expect(related.get(30)).toEqual([10, 20]);
  });

  it("ignores words that most episodes have", () => {
    const titles = Object.fromEntries(
      Array.from({ length: 60 }, (_, i) => [i + 1, "サロショ"])
    );
    expect(relatedEpisodeIds(episodes(60, { titles })).get(10)).toEqual([]);
  });

  it("ignores the titles in links to other episodes", () => {
    const item = (id: number) =>
      `<li>${id}. サロショ / <a href="${url(id)}">${url(id)}</a></li>`;
    const related = relatedEpisodeIds(
      episodes(60, {
        titles: { 10: "サロショ" },
        descriptions: {
          60: `<ul>${[1, 2, 3, 4, 5, 10].map(item).join("")}</ul>`,
        },
      })
    );
    expect(related.get(60)).toContain(10);
    expect(related.get(10)).toEqual([]);
  });

  it("still uses mentions for an episode without an embedding", () => {
    const input = episodes(60, { descriptions: { 10: links(20) } });
    input[9].distances = {};
    for (const { distances } of input) delete distances[10];
    const related = relatedEpisodeIds(input);
    expect(related.get(10)).toEqual([20]);
    expect(related.get(20)).toEqual([10]);
  });
});
