// Episode queries for the route loaders, answered from the snapshot
// (see ./snapshot.ts). Loaders only run while prerendering and in
// `npm run dev`; the deployed site never calls these.
import type { Episode } from "@/types/episode";
import { loadSnapshot, type Snapshot, type SnapshotEpisode } from "./snapshot";

let cached: Snapshot | undefined;

function snapshot(): Snapshot {
  // In dev, re-read so that a new data/episodes.json shows up without a
  // restart; the build reads it once.
  if (!cached || import.meta.env.DEV) {
    cached = loadSnapshot();
  }
  return cached;
}

function toEpisode(source: SnapshotEpisode): Episode {
  return {
    id: source.id,
    title: source.title,
    publishedAt: new Date(source.publishedAt),
    duration: source.duration,
    imageUrl: source.imageUrl,
    description: source.description,
    enclosureUrl: source.enclosureUrl,
    spotifyId: source.spotifyId,
    applePodcastId: source.applePodcastId,
    youtubeId: source.youtubeId,
  };
}

// Newest first.
export function listEpisodes({
  skip = 0,
  take,
}: { skip?: number; take?: number } = {}): Episode[] {
  const episodes = snapshot().episodes;
  const end = take === undefined ? undefined : skip + take;
  return episodes.slice(skip, end).map(toEpisode);
}

export function countEpisodes(): number {
  return snapshot().episodes.length;
}

export function findEpisode(id: number): Episode | null {
  const found = snapshot().episodes.find((episode) => episode.id === id);
  return found ? toEpisode(found) : null;
}

// In the order of `ids`; unknown ids are skipped.
export function findEpisodes(ids: number[]): Episode[] {
  const byId = new Map(snapshot().episodes.map((e) => [e.id, e]));
  return ids
    .map((id) => byId.get(id))
    .filter((e): e is SnapshotEpisode => e !== undefined)
    .map(toEpisode);
}

export function findRelatedEpisodes(id: number): Episode[] {
  const found = snapshot().episodes.find((episode) => episode.id === id);
  return found ? findEpisodes(found.relatedEpisodeIds) : [];
}
