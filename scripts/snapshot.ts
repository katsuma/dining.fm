// Makes the episode snapshots the site is built from (app/data/snapshot.ts).
//
//   node scripts/snapshot.ts [--out data/episodes.json]
//     Reads every episode from the database in one query, with the related
//     episodes computed from the embeddings, and writes a full snapshot.
//     Needs POSTGRES_URL (environment or .env). Read only.
//
//   node scripts/snapshot.ts sample [--from data/episodes.json]
//     Writes data/sample-episodes.json, the committed sample used by
//     Vercel Preview builds, from a full snapshot. No database access.
//
// scripts/release runs the first form; run the second when the sample
// should be refreshed, and commit the result.
import { writeFileSync, mkdirSync, existsSync, readFileSync } from "node:fs";
import { parseEnv } from "node:util";
import path from "node:path";
import { pathToFileURL } from "node:url";
import pg from "pg";

import {
  FULL_SNAPSHOT_PATH,
  SAMPLE_SNAPSHOT_PATH,
  SNAPSHOT_FORMAT,
  readSnapshotFile,
  validateSnapshot,
  type Snapshot,
  type SnapshotEpisode,
} from "../app/data/snapshot.ts";

const RELATED_EPISODE_COUNT = 5;
// Enough for a second list page (20 per page) plus room for related ones.
const SAMPLE_LATEST_COUNT = 22;

// One query for everything. Related episodes are the nearest neighbours by
// cosine distance, as the episode page used to ask the database for at
// runtime. The pgvector operator lives in the public schema, hence
// OPERATOR(public.<=>).
const SNAPSHOT_QUERY = `
  SELECT
    e.id,
    e.title,
    -- published_at is a timestamp without time zone holding UTC (as Prisma
    -- wrote and read it). Format it here: pg would read it in the local
    -- time zone of the machine running the release.
    to_char(e.published_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') AS "publishedAt",
    e.duration,
    e.image_url AS "imageUrl",
    e.description,
    e.enclosure_url AS "enclosureUrl",
    e.spotify_id AS "spotifyId",
    e.apple_podcast_id AS "applePodcastId",
    e.youtube_id AS "youtubeId",
    COALESCE(related.ids, '{}') AS "relatedEpisodeIds"
  FROM diningfm.episodes e
  LEFT JOIN LATERAL (
    SELECT array_agg(nearest.id ORDER BY nearest.distance) AS ids
    FROM (
      SELECT other.id,
             other.embedding OPERATOR(public.<=>) e.embedding AS distance
      FROM diningfm.episodes other
      WHERE other.id <> e.id
        AND other.embedding IS NOT NULL
        AND e.embedding IS NOT NULL
      ORDER BY distance
      LIMIT ${RELATED_EPISODE_COUNT}
    ) nearest
  ) related ON true
  ORDER BY e.id DESC
`;

type Row = SnapshotEpisode;

function option(args: string[], name: string, fallback: string): string {
  const index = args.indexOf(name);
  return index >= 0 && args[index + 1] ? args[index + 1] : fallback;
}

function writeSnapshot(filePath: string, snapshot: Snapshot): void {
  validateSnapshot(snapshot, filePath);
  mkdirSync(path.dirname(filePath), { recursive: true });
  writeFileSync(filePath, JSON.stringify(snapshot, null, 2) + "\n");
}

// POSTGRES_URL from the environment, else from .env. Only this one value is
// read: loading all of .env into process.env would hand variables such as
// VERCEL_PROJECT_ID to the Vercel CLI that scripts/release runs.
export function databaseUrl(): string {
  const fromEnv = process.env.POSTGRES_URL;
  if (fromEnv) return fromEnv;
  if (existsSync(".env")) {
    const fromFile = parseEnv(readFileSync(".env", "utf8")).POSTGRES_URL;
    if (fromFile) return fromFile;
  }
  throw new Error("POSTGRES_URL is not set (environment or .env)");
}

export async function fetchSnapshot(
  connectionString: string
): Promise<Snapshot> {
  const client = new pg.Client({ connectionString });
  await client.connect();
  try {
    const { rows } = await client.query<Row>(SNAPSHOT_QUERY);
    return {
      format: SNAPSHOT_FORMAT,
      kind: "production",
      generatedAt: new Date().toISOString(),
      episodes: rows.map((row) => ({
        id: row.id,
        title: row.title,
        publishedAt: row.publishedAt,
        duration: row.duration,
        imageUrl: row.imageUrl,
        description: row.description,
        enclosureUrl: row.enclosureUrl,
        spotifyId: row.spotifyId,
        applePodcastId: row.applePodcastId,
        youtubeId: row.youtubeId,
        relatedEpisodeIds: row.relatedEpisodeIds.map(Number),
      })),
    };
  } finally {
    await client.end();
  }
}

// The newest episodes, plus the related episodes of the newest one that has
// any, so that its page shows a full related list. Related ids outside the
// sample are dropped.
export function makeSample(full: Snapshot): {
  sample: Snapshot;
  anchorId: number | null;
} {
  const latest = full.episodes.slice(0, SAMPLE_LATEST_COUNT);
  const anchor = latest.find((e) => e.relatedEpisodeIds.length > 0) ?? null;
  const ids = new Set(latest.map((e) => e.id));
  for (const id of anchor?.relatedEpisodeIds ?? []) ids.add(id);

  const episodes = full.episodes
    .filter((e) => ids.has(e.id))
    .map((e) => ({
      ...e,
      relatedEpisodeIds: e.relatedEpisodeIds.filter((id) => ids.has(id)),
    }));
  return {
    sample: {
      format: SNAPSHOT_FORMAT,
      kind: "sample",
      generatedAt: new Date().toISOString(),
      episodes,
    },
    anchorId: anchor?.id ?? null,
  };
}

async function main(args: string[]): Promise<void> {
  if (args[0] === "sample") {
    const from = option(args, "--from", FULL_SNAPSHOT_PATH);
    const { sample, anchorId } = makeSample(readSnapshotFile(from));
    writeSnapshot(SAMPLE_SNAPSHOT_PATH, sample);
    console.log(
      `snapshot: wrote ${SAMPLE_SNAPSHOT_PATH} with ${sample.episodes.length} episodes ` +
        `(${sample.episodes.at(-1)?.id}..${sample.episodes[0].id}); ` +
        `episode ${anchorId} shows related episodes`
    );
    return;
  }

  const out = option(args, "--out", FULL_SNAPSHOT_PATH);
  const snapshot = await fetchSnapshot(databaseUrl());
  writeSnapshot(out, snapshot);
  const withRelated = snapshot.episodes.filter(
    (e) => e.relatedEpisodeIds.length > 0
  ).length;
  console.log(
    `snapshot: wrote ${out} with ${snapshot.episodes.length} episodes, newest ${snapshot.episodes[0].id}; ` +
      `${withRelated} have related episodes`
  );
}

// import.meta.main needs Node 24.2+; this works on every Node 24.
if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  main(process.argv.slice(2)).catch((error: unknown) => {
    console.error(`snapshot: ${(error as Error).message}`);
    process.exit(1);
  });
}
