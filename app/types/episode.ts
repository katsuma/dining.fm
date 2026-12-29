// An episode as the pages use it: a snapshot episode (app/data/snapshot.ts)
// with its publication date parsed.
export type Episode = {
  id: number;
  title: string;
  publishedAt: Date;
  duration: string;
  imageUrl: string;
  description: string;
  enclosureUrl: string;
  spotifyId: string | null;
  applePodcastId: string | null;
  youtubeId: string | null;
};
