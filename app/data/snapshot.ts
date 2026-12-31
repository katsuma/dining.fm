// The episode snapshot: the only data source of the site.
//
// Pages are prerendered at build time from a JSON snapshot of the episodes
// table, so neither the build nor the deployed site reads the database:
//
// - data/episodes.json         Full snapshot made by scripts/snapshot from
//                              the database (one query). Not in git.
// - data/sample-episodes.json  A few published episodes, committed, used by
//                              Vercel Preview builds and when there is no
//                              full snapshot locally.
//
// Production builds must be given a full snapshot through DININGFM_SNAPSHOT
// (scripts/release does this); see selectSnapshotSource.
//
// This module is plain TypeScript with no path aliases so that Node can run
// it directly from scripts/*.ts (type stripping).
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

export const SNAPSHOT_FORMAT = 1;
export const FULL_SNAPSHOT_PATH = "data/episodes.json";
export const SAMPLE_SNAPSHOT_PATH = "data/sample-episodes.json";
export const SNAPSHOT_ENV_KEY = "DININGFM_SNAPSHOT";

export type SnapshotKind = "production" | "sample";

// Only what the site shows. No embeddings, transcripts or summaries.
export type SnapshotEpisode = {
  id: number;
  title: string;
  publishedAt: string; // ISO 8601
  duration: string;
  imageUrl: string;
  description: string;
  enclosureUrl: string;
  spotifyId: string | null;
  applePodcastId: string | null;
  youtubeId: string | null;
  // In the order shown, chosen by scripts/related.ts. Can be empty, or
  // longer than usual for an episode that links to many others.
  relatedEpisodeIds: number[];
};

export type Snapshot = {
  format: typeof SNAPSHOT_FORMAT;
  kind: SnapshotKind;
  generatedAt: string;
  // Sorted by id, newest first.
  episodes: SnapshotEpisode[];
};

export class SnapshotError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "SnapshotError";
  }
}

const STRING_FIELDS = [
  "title",
  "publishedAt",
  "duration",
  "imageUrl",
  "description",
  "enclosureUrl",
] as const;
const NULLABLE_STRING_FIELDS = [
  "spotifyId",
  "applePodcastId",
  "youtubeId",
] as const;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

// Checks the shape and consistency of a parsed snapshot and returns it typed.
// Throws a SnapshotError listing the first problems found.
export function validateSnapshot(value: unknown, label = "snapshot"): Snapshot {
  const problems: string[] = [];

  if (!isRecord(value)) {
    throw new SnapshotError(`${label}: not a JSON object`);
  }
  if (value.format !== SNAPSHOT_FORMAT) {
    problems.push(`format must be ${SNAPSHOT_FORMAT}`);
  }
  if (value.kind !== "production" && value.kind !== "sample") {
    problems.push(`kind must be "production" or "sample"`);
  }
  if (
    typeof value.generatedAt !== "string" ||
    Number.isNaN(Date.parse(value.generatedAt))
  ) {
    problems.push("generatedAt must be an ISO date");
  }
  if (!Array.isArray(value.episodes) || value.episodes.length === 0) {
    problems.push("episodes must be a non-empty array");
    throw new SnapshotError(`${label}: ${problems.join("; ")}`);
  }

  const ids = new Set<number>();
  let previousId = Infinity;
  value.episodes.forEach((episode: unknown, index: number) => {
    const where = `episodes[${index}]`;
    if (!isRecord(episode)) {
      problems.push(`${where} is not an object`);
      return;
    }
    const id = episode.id;
    if (!Number.isInteger(id) || (id as number) <= 0) {
      problems.push(`${where}.id must be a positive integer`);
      return;
    }
    if (ids.has(id as number)) problems.push(`${where}: duplicate id ${id}`);
    if ((id as number) >= previousId) {
      problems.push(`${where}: episodes must be sorted by id, newest first`);
    }
    ids.add(id as number);
    previousId = id as number;

    for (const field of STRING_FIELDS) {
      if (typeof episode[field] !== "string" || episode[field] === "") {
        problems.push(`episode ${id}: ${field} must be a non-empty string`);
      }
    }
    if (Number.isNaN(Date.parse(String(episode.publishedAt)))) {
      problems.push(`episode ${id}: publishedAt must be an ISO date`);
    }
    for (const field of NULLABLE_STRING_FIELDS) {
      if (episode[field] !== null && typeof episode[field] !== "string") {
        problems.push(`episode ${id}: ${field} must be a string or null`);
      }
    }
    if (
      !Array.isArray(episode.relatedEpisodeIds) ||
      !episode.relatedEpisodeIds.every((r) => Number.isInteger(r))
    ) {
      problems.push(`episode ${id}: relatedEpisodeIds must be integers`);
    }
    for (const key of Object.keys(episode)) {
      if (
        key !== "id" &&
        key !== "relatedEpisodeIds" &&
        !(STRING_FIELDS as readonly string[]).includes(key) &&
        !(NULLABLE_STRING_FIELDS as readonly string[]).includes(key)
      ) {
        problems.push(`episode ${id}: unexpected field ${key}`);
      }
    }
  });

  // Related episodes must point at episodes in the same snapshot.
  for (const episode of value.episodes as SnapshotEpisode[]) {
    if (!Array.isArray(episode?.relatedEpisodeIds)) continue;
    for (const relatedId of episode.relatedEpisodeIds) {
      if (relatedId === episode.id || !ids.has(relatedId)) {
        problems.push(
          `episode ${episode.id}: related episode ${relatedId} is not in the snapshot`
        );
      }
    }
  }

  if (problems.length > 0) {
    const shown = problems.slice(0, 10).join("\n  ");
    const more =
      problems.length > 10 ? `\n  (${problems.length - 10} more)` : "";
    throw new SnapshotError(`${label} is invalid:\n  ${shown}${more}`);
  }
  return value as Snapshot;
}

export function readSnapshotFile(filePath: string): Snapshot {
  let parsed: unknown;
  try {
    parsed = JSON.parse(readFileSync(filePath, "utf8"));
  } catch (error) {
    throw new SnapshotError(
      `cannot read ${filePath}: ${(error as Error).message}`
    );
  }
  return validateSnapshot(parsed, filePath);
}

export type SnapshotSource = { path: string; kind: SnapshotKind };

type SourceEnv = Record<string, string | undefined>;

// Decides which snapshot a build (or `npm run dev`) reads.
//
// 1. DININGFM_SNAPSHOT set: that file, which must be a full snapshot.
//    scripts/release sets it.
// 2. A production build without it (VERCEL_ENV=production, e.g. Vercel
//    building main after a merge): fail, so a site made from sample data
//    can never reach production.
// 3. data/episodes.json if it exists (local builds and dev with real data).
// 4. data/sample-episodes.json (Vercel Preview, CI, fresh clones).
export function selectSnapshotSource(
  env: SourceEnv = process.env,
  rootDir: string = process.cwd()
): SnapshotSource {
  const explicit = env[SNAPSHOT_ENV_KEY];
  if (explicit) {
    return { path: path.resolve(rootDir, explicit), kind: "production" };
  }
  if (env.VERCEL_ENV === "production") {
    throw new SnapshotError(
      `Production builds read a full episode snapshot given in ${SNAPSHOT_ENV_KEY}, ` +
        "which scripts/release creates. Deploy to production with scripts/release " +
        "instead of building main on Vercel."
    );
  }
  const full = path.resolve(rootDir, FULL_SNAPSHOT_PATH);
  if (existsSync(full)) {
    return { path: full, kind: "production" };
  }
  return { path: path.resolve(rootDir, SAMPLE_SNAPSHOT_PATH), kind: "sample" };
}

export function loadSnapshot(
  env: SourceEnv = process.env,
  rootDir: string = process.cwd()
): Snapshot {
  const source = selectSnapshotSource(env, rootDir);
  const snapshot = readSnapshotFile(source.path);
  if (snapshot.kind !== source.kind) {
    throw new SnapshotError(
      `${source.path} is a ${snapshot.kind} snapshot, but a ${source.kind} snapshot is required here`
    );
  }
  return snapshot;
}

export type SnapshotDiff = {
  added: number[];
  removed: number[];
  changed: number[];
  previousLatestId: number;
  latestId: number;
};

export function diffSnapshots(
  previous: Snapshot,
  next: Snapshot
): SnapshotDiff {
  const previousById = new Map(previous.episodes.map((e) => [e.id, e]));
  const nextIds = new Set(next.episodes.map((e) => e.id));
  const added: number[] = [];
  const changed: number[] = [];
  for (const episode of next.episodes) {
    const before = previousById.get(episode.id);
    if (!before) added.push(episode.id);
    else if (JSON.stringify(before) !== JSON.stringify(episode)) {
      changed.push(episode.id);
    }
  }
  const removed = previous.episodes
    .map((e) => e.id)
    .filter((id) => !nextIds.has(id));
  return {
    added,
    removed,
    changed,
    previousLatestId: previous.episodes[0].id,
    latestId: next.episodes[0].id,
  };
}

// Reasons not to release `next` after `previous`. Empty when it looks safe.
export function releaseBlockers(
  previous: Snapshot | null,
  next: Snapshot,
  latestFeedEpisodeId: number | null
): string[] {
  const blockers: string[] = [];
  if (next.kind !== "production") {
    blockers.push(`the snapshot is a ${next.kind} snapshot`);
  }
  if (
    latestFeedEpisodeId !== null &&
    !next.episodes.some((e) => e.id === latestFeedEpisodeId)
  ) {
    blockers.push(
      `episode ${latestFeedEpisodeId}, the newest in the RSS feed, is not in the database (run scripts/import-feed first)`
    );
  }
  if (previous) {
    const diff = diffSnapshots(previous, next);
    if (diff.removed.length > 0) {
      blockers.push(
        `${diff.removed.length} episode(s) of the last release are missing: ${diff.removed.slice(0, 10).join(", ")}`
      );
    }
    if (next.episodes.length < previous.episodes.length) {
      blockers.push(
        `fewer episodes than the last release (${next.episodes.length} < ${previous.episodes.length})`
      );
    }
    if (diff.latestId < diff.previousLatestId) {
      blockers.push(
        `the newest episode went back from ${diff.previousLatestId} to ${diff.latestId}`
      );
    }
  }
  return blockers;
}
