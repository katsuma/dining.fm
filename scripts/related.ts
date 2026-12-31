// Chooses the related episodes shown on each episode page. Pure functions:
// scripts/snapshot.ts reads the descriptions and the embedding distances
// from the database and stores the result in the snapshot.
//
// In this order, without duplicates:
//
// 1. Episodes whose URL is in the description, in the order written. All of
//    them, even more than RELATED_EPISODE_COUNT.
// 2. Episodes whose description has the URL of this one, newest first,
//    except round-ups that link to many episodes.
// 3. The most similar episodes, by embedding and by the words of the title
//    and description, if they are similar enough.
//
// 2 and 3 only fill the list up to RELATED_EPISODE_COUNT. An episode with
// nothing similar to it gets a short list, or none.

export const RELATED_EPISODE_COUNT = 5;

// An episode linking to more episodes than this is a round-up (a review of
// the year, say). Being listed there does not make an episode related to it.
const ROUND_UP_LINK_COUNT = 5;

// Similarity is closeness by embedding plus WORD_WEIGHT times the similarity
// of the words (0 to 1), and must be at least MIN_SIMILARITY.
//
// A plain embedding distance cannot tell related from unrelated: some
// episodes are fairly near to everything. So closeness is how much shorter
// the distance is than the mean distance of the two episodes to their
// NEIGHBOUR_COUNT nearest ones. The words find episodes that share a name or
// a subject the embedding misses. A pair far apart by embedding (closeness
// under MIN_CLOSENESS) is left out whatever words it shares.
//
// All embeddings must be made from keywords, not from prose: embeddings of
// prose are near to each other whatever they are about.
//
// The values were chosen by comparing the lists of all 204 episodes at the
// end of 2026, for both wrong and missing ones. Review them if the embedding
// model or its input changes.
const NEIGHBOUR_COUNT = 50;
const WORD_WEIGHT = 2;
const MIN_SIMILARITY = 0.26;
const MIN_CLOSENESS = -0.05;

// A word in the title counts as if it were written this many times.
const TITLE_REPEAT = 3;

export type RelatedInput = {
  id: number;
  title: string;
  description: string;
  // Cosine distance to every other of the episodes that has an embedding, by
  // id. Empty if this one has none.
  distances: Record<string, number>;
};

const EPISODE_URL = /https?:\/\/(?:www\.)?dining\.fm\/episodes\/(\d+)/gi;

// Ids of the episodes whose URL is in a description, in the order written.
export function mentionedEpisodeIds(description: string): number[] {
  const ids = [...description.matchAll(EPISODE_URL)].map((m) => Number(m[1]));
  return [...new Set(ids)];
}

// Mean distance to the nearest episodes: small for an episode that is near
// to many others.
function neighbourhoodDistance(distances: Record<string, number>): number {
  const nearest = Object.values(distances)
    .sort((a, b) => a - b)
    .slice(0, NEIGHBOUR_COUNT);
  return nearest.reduce((sum, d) => sum + d, 0) / nearest.length;
}

const segmenter = new Intl.Segmenter("ja", { granularity: "word" });

function words(text: string): string[] {
  return [...segmenter.segment(text.normalize("NFKC").toLowerCase())]
    .filter((s) => s.isWordLike)
    .map((s) => s.segment)
    .filter(
      (word) =>
        word.length > 1 &&
        !/^\d+$/.test(word) &&
        // Particles, auxiliaries and the like.
        !/^[ぁ-ん]{2,3}$/.test(word)
    );
}

// The text of a description, without list items that link to other episodes:
// their titles say what those episodes are about, not this one.
function ownText(description: string): string {
  return (
    description
      .replace(/<li\b[^>]*>.*?<\/li>/gis, (item) =>
        mentionedEpisodeIds(item).length > 0 ? " " : item
      )
      .replace(/<[^>]+>/g, " ")
      // Only ASCII, so that Japanese text right after a URL is kept.
      .replace(/https?:\/\/[!-~]+|&#?\w+;/g, " ")
  );
}

// Unit vectors of word weights (TF-IDF). Words of only one episode are left
// out, as they cannot match, and so are words of most episodes: they would be
// all that a short description has.
function wordVectors(
  episodes: RelatedInput[]
): Map<number, Map<string, number>> {
  const counts = episodes.map(({ title, description }) => {
    const count = new Map<string, number>();
    const add = (word: string, n: number) =>
      count.set(word, (count.get(word) ?? 0) + n);
    for (const word of words(title)) add(word, TITLE_REPEAT);
    for (const word of words(ownText(description))) add(word, 1);
    return count;
  });
  const episodeCount = new Map<string, number>();
  for (const count of counts) {
    for (const word of count.keys()) {
      episodeCount.set(word, (episodeCount.get(word) ?? 0) + 1);
    }
  }
  return new Map(
    counts.map((count, index) => {
      const weights = [...count]
        .filter(([word]) => {
          const n = episodeCount.get(word)!;
          return n > 1 && n <= episodes.length / 2;
        })
        .map(([word, n]): [string, number] => [
          word,
          (1 + Math.log(n)) *
            Math.log(episodes.length / episodeCount.get(word)!),
        ]);
      const length = Math.hypot(...weights.map(([, weight]) => weight)) || 1;
      return [
        episodes[index].id,
        new Map(weights.map(([word, weight]) => [word, weight / length])),
      ];
    })
  );
}

function dot(a: Map<string, number>, b: Map<string, number>): number {
  let sum = 0;
  for (const [word, weight] of a) sum += weight * (b.get(word) ?? 0);
  return sum;
}

// Related episode ids of every episode.
export function relatedEpisodeIds(
  episodes: RelatedInput[]
): Map<number, number[]> {
  const known = new Set(episodes.map((e) => e.id));
  const mentions = new Map<number, number[]>();
  const neighbourhood = new Map<number, number>();
  for (const { id, description, distances } of episodes) {
    mentions.set(
      id,
      mentionedEpisodeIds(description).filter((m) => m !== id && known.has(m))
    );
    neighbourhood.set(id, neighbourhoodDistance(distances));
  }

  const mentionedBy = new Map<number, number[]>();
  for (const [id, targets] of mentions) {
    if (targets.length > ROUND_UP_LINK_COUNT) continue;
    for (const target of targets) {
      mentionedBy.set(target, [...(mentionedBy.get(target) ?? []), id]);
    }
  }

  const vectors = wordVectors(episodes);

  return new Map(
    episodes.map(({ id, distances }) => {
      const similar = Object.entries(distances)
        .map(([key, distance]) => {
          const other = Number(key);
          const closeness =
            (neighbourhood.get(id)! + neighbourhood.get(other)!) / 2 - distance;
          const shared = dot(vectors.get(id)!, vectors.get(other)!);
          return {
            other,
            closeness,
            similarity: closeness + WORD_WEIGHT * shared,
          };
        })
        .filter(
          ({ closeness, similarity }) =>
            closeness >= MIN_CLOSENESS && similarity >= MIN_SIMILARITY
        )
        .sort((a, b) => b.similarity - a.similarity)
        .map(({ other }) => other);

      const related = new Set(mentions.get(id));
      const fill = [
        ...(mentionedBy.get(id) ?? []).sort((a, b) => b - a),
        ...similar,
      ];
      for (const other of fill) {
        if (related.size >= RELATED_EPISODE_COUNT) break;
        related.add(other);
      }
      return [id, [...related]];
    })
  );
}
