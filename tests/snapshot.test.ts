import { mkdtempSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { describe, expect, it } from "vitest";

import {
  SnapshotError,
  loadSnapshot,
  releaseBlockers,
  selectSnapshotSource,
  validateSnapshot,
  type Snapshot,
  type SnapshotEpisode,
} from "@/data/snapshot";
import { makeSample } from "../scripts/snapshot.ts";
import sampleSnapshot from "../data/sample-episodes.json";

function episode(
  id: number,
  relatedEpisodeIds: number[] = []
): SnapshotEpisode {
  return {
    id,
    title: `Episode ${id}`,
    publishedAt: new Date(Date.UTC(2026, 0, id)).toISOString(),
    duration: "00:30:00",
    imageUrl: `https://example.com/${id}.png`,
    description: "<p>description</p>",
    enclosureUrl: `https://example.com/${id}.mp3`,
    spotifyId: null,
    applePodcastId: null,
    youtubeId: null,
    relatedEpisodeIds,
  };
}

function snapshot(
  ids: number[],
  kind: Snapshot["kind"] = "production"
): Snapshot {
  return {
    format: 1,
    kind,
    generatedAt: "2026-12-29T00:00:00.000Z",
    episodes: ids.map((id) => episode(id)),
  };
}

function projectWith(files: Record<string, Snapshot>): string {
  const root = mkdtempSync(path.join(tmpdir(), "snapshot-test-"));
  mkdirSync(path.join(root, "data"));
  for (const [name, content] of Object.entries(files)) {
    writeFileSync(path.join(root, name), JSON.stringify(content));
  }
  return root;
}

describe("validateSnapshot", () => {
  it("accepts the committed sample", () => {
    const sample = validateSnapshot(sampleSnapshot);
    expect(sample.kind).toBe("sample");
    // Enough for /episodes/page/2.
    expect(sample.episodes.length).toBeGreaterThan(20);
    expect(sample.episodes.some((e) => e.relatedEpisodeIds.length > 0)).toBe(
      true
    );
  });

  it("rejects an empty snapshot", () => {
    expect(() => validateSnapshot(snapshot([]))).toThrow(SnapshotError);
  });

  it("rejects fields the site does not show, such as embeddings", () => {
    const withEmbedding = snapshot([2, 1]);
    (withEmbedding.episodes[0] as Record<string, unknown>).embedding = [0.1];
    expect(() => validateSnapshot(withEmbedding)).toThrow(/embedding/);
  });

  it("rejects related episodes outside the snapshot and unsorted ids", () => {
    const dangling = snapshot([2, 1]);
    dangling.episodes[0].relatedEpisodeIds = [99];
    expect(() => validateSnapshot(dangling)).toThrow(/related episode 99/);
    expect(() => validateSnapshot(snapshot([1, 2]))).toThrow(/sorted/);
  });
});

describe("selectSnapshotSource", () => {
  it("fails a production build without a full snapshot", () => {
    const root = projectWith({ "data/episodes.json": snapshot([1]) });
    expect(() =>
      selectSnapshotSource({ VERCEL_ENV: "production" }, root)
    ).toThrow(/scripts\/release/);
  });

  it("uses the snapshot given by scripts/release, which must be full", () => {
    const root = projectWith({
      "data/next.json": snapshot([2, 1]),
      "data/sample.json": snapshot([2, 1], "sample"),
    });
    const env = {
      VERCEL_ENV: "production",
      DININGFM_SNAPSHOT: "data/next.json",
    };
    expect(loadSnapshot(env, root).episodes).toHaveLength(2);
    expect(() =>
      loadSnapshot({ ...env, DININGFM_SNAPSHOT: "data/sample.json" }, root)
    ).toThrow(/sample snapshot/);
  });

  it("prefers a local full snapshot and falls back to the sample", () => {
    const full = projectWith({
      "data/episodes.json": snapshot([3, 2, 1]),
      "data/sample-episodes.json": snapshot([1], "sample"),
    });
    expect(loadSnapshot({ VERCEL_ENV: "preview" }, full).kind).toBe(
      "production"
    );
    const sampleOnly = projectWith({
      "data/sample-episodes.json": snapshot([1], "sample"),
    });
    expect(loadSnapshot({ VERCEL_ENV: "preview" }, sampleOnly).kind).toBe(
      "sample"
    );
  });
});

describe("releaseBlockers", () => {
  it("passes a snapshot that only adds episodes", () => {
    expect(releaseBlockers(snapshot([2, 1]), snapshot([3, 2, 1]), 3)).toEqual(
      []
    );
  });

  it("stops when episodes disappear or the newest one is missing", () => {
    expect(releaseBlockers(snapshot([3, 2, 1]), snapshot([3, 2]), 3)).toEqual([
      "1 episode(s) of the last release are missing: 1",
      "fewer episodes than the last release (2 < 3)",
    ]);
    expect(releaseBlockers(null, snapshot([2, 1]), 3)[0]).toMatch(
      /episode 3, the newest in the RSS feed/
    );
    expect(releaseBlockers(null, snapshot([1], "sample"), null)).toEqual([
      "the snapshot is a sample snapshot",
    ]);
  });
});

describe("makeSample", () => {
  it("keeps the newest episodes and the related ones of the newest", () => {
    const full = snapshot(Array.from({ length: 40 }, (_, i) => 40 - i));
    full.episodes[0].relatedEpisodeIds = [5, 39, 3];
    const { sample, anchorId } = makeSample(full);
    expect(anchorId).toBe(40);
    expect(sample.kind).toBe("sample");
    expect(sample.episodes.map((e) => e.id)).toContain(5);
    expect(sample.episodes.map((e) => e.id)).toContain(3);
    expect(sample.episodes[0].relatedEpisodeIds).toEqual([5, 39, 3]);
    expect(() => validateSnapshot(sample)).not.toThrow();
  });
});
