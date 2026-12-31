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
// 3. The nearest episodes by embedding, if they are near enough.
//
// 2 and 3 only fill the list up to RELATED_EPISODE_COUNT. An episode with
// nothing close to it gets a short list, or none.

export const RELATED_EPISODE_COUNT = 5;

// An episode linking to more episodes than this is a round-up (a review of
// the year, say). Being listed there does not make an episode related to it.
const ROUND_UP_LINK_COUNT = 5;

// A plain distance cannot tell related from unrelated: some episodes are
// fairly near to everything, in part because their embedding was made from
// prose and not from keywords. So a distance is compared with how near each
// of the two episodes is to its NEIGHBOUR_COUNT nearest ones on average
// (see closeness), and must be shorter than that by MIN_CLOSENESS.
//
// Both values were chosen by reading the lists of all 204 episodes at the
// end of 2026. Review them if the embedding model or its input changes.
const NEIGHBOUR_COUNT = 50;
const MIN_CLOSENESS = 0.095;

export type RelatedInput = {
  id: number;
  description: string;
  // Cosine distance to every other episode, by id. Empty without an
  // embedding.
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

  return new Map(
    episodes.map(({ id, distances }) => {
      const closeness = (other: number) =>
        (neighbourhood.get(id)! + neighbourhood.get(other)!) / 2 -
        distances[other];
      const near = Object.keys(distances)
        .map(Number)
        .filter(
          (other) => known.has(other) && closeness(other) >= MIN_CLOSENESS
        )
        .sort((a, b) => closeness(b) - closeness(a));

      const related = new Set(mentions.get(id));
      const fill = [
        ...(mentionedBy.get(id) ?? []).sort((a, b) => b - a),
        ...near,
      ];
      for (const other of fill) {
        if (related.size >= RELATED_EPISODE_COUNT) break;
        related.add(other);
      }
      return [id, [...related]];
    })
  );
}
