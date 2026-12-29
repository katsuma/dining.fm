// Builds dining.fm from a fresh episode snapshot on this machine and deploys
// it to production. This is the only way production changes: merging to
// main does not deploy (vercel.json turns off Git deployments of main, and
// a production build without a snapshot fails).
//
// The deployment is first staged: a production deployment that is not on
// dining.fm yet (--skip-domain). It is checked at its own URL and only then
// promoted to dining.fm, so a broken build never reaches the domain.
//
//   scripts/release                snapshot, build, check, confirm, stage,
//                                  check the staged deployment, promote
//   scripts/release --dry-run      snapshot, build and check only
//   scripts/release --staged-only  everything up to checking the staged
//                                  deployment; never promotes, and keeps
//                                  data/episodes.json as it is
//
// Options:
//   --skip-git-check   with --dry-run or --staged-only only: allow
//                      uncommitted changes or a commit other than origin/main
//   --skip-feed-check  do not require the newest RSS feed episode in the DB
//
// Needs Node 24+, POSTGRES_URL (environment or .env), and a Vercel CLI login
// linked to the project (see README, "Releasing").
import { spawnSync, type SpawnSyncOptions } from "node:child_process";
import {
  existsSync,
  readFileSync,
  readdirSync,
  renameSync,
  copyFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { randomUUID } from "node:crypto";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { createInterface } from "node:readline/promises";

import {
  FULL_SNAPSHOT_PATH,
  diffSnapshots,
  readSnapshotFile,
  releaseBlockers,
  type Snapshot,
} from "../app/data/snapshot.ts";
import { databaseUrl, fetchSnapshot } from "./snapshot.ts";

const VERCEL_CLI = "vercel@68";
const PRODUCTION_URL = "https://dining.fm";
const FEED_URL = "https://anchor.fm/s/d89790f4/podcast/rss";
const NEXT_SNAPSHOT_PATH = "data/episodes.next.json";
const PREVIOUS_SNAPSHOT_PATH = "data/episodes.prev.json";
const OUTPUT_DIR = ".vercel/output";
// Written into the build so the release can tell its own deployment apart
// from an older one still on the domain (e.g. after a rollback), even when
// no episode changed.
const RELEASE_MARKER_PATH = "/release.json";
// Values of these variables are public and expected in the output.
const PUBLIC_ENV_KEYS = new Set(["BASE_URL"]);

class ReleaseError extends Error {}

function step(title: string): void {
  console.log(`\n== ${title}`);
}

function run(
  command: string,
  args: string[],
  options: SpawnSyncOptions = {}
): string {
  const result = spawnSync(command, args, {
    stdio: ["inherit", "pipe", "inherit"],
    encoding: "utf8",
    ...options,
  });
  if (result.status !== 0) {
    throw new ReleaseError(
      `\`${command} ${args.join(" ")}\` failed (exit ${result.status})`
    );
  }
  return String(result.stdout ?? "").trim();
}

function vercel(args: string[], options: SpawnSyncOptions = {}): string {
  return run("npx", ["--yes", VERCEL_CLI, ...args], options);
}

// 1. The release is exactly origin/main.
function checkGit(skip: boolean): string {
  run("git", ["fetch", "--quiet", "origin", "main"]);
  const head = run("git", ["rev-parse", "HEAD"]);
  const main = run("git", ["rev-parse", "origin/main"]);
  const dirty = run("git", ["status", "--porcelain"]);
  const problems: string[] = [];
  if (head !== main) {
    problems.push(
      `HEAD ${head.slice(0, 7)} is not origin/main ${main.slice(0, 7)}`
    );
  }
  if (dirty) problems.push("there are uncommitted changes");
  if (problems.length > 0) {
    if (!skip) throw new ReleaseError(problems.join("; "));
    console.log(`warning (--skip-git-check): ${problems.join("; ")}`);
  } else {
    console.log(`origin/main ${main.slice(0, 7)}, clean`);
  }
  return head;
}

async function latestFeedEpisodeId(): Promise<number> {
  const response = await fetch(FEED_URL);
  if (!response.ok) {
    throw new ReleaseError(
      `cannot fetch the RSS feed (HTTP ${response.status})`
    );
  }
  const xml = await response.text();
  const numbers = [
    ...xml.matchAll(/<itunes:episode>(\d+)<\/itunes:episode>/g),
  ].map((m) => Number(m[1]));
  if (numbers.length === 0) {
    throw new ReleaseError("no <itunes:episode> in the RSS feed");
  }
  return Math.max(...numbers);
}

// 2. One query for everything, then checks against the last release.
async function makeSnapshot(skipFeedCheck: boolean): Promise<{
  next: Snapshot;
  previous: Snapshot | null;
}> {
  const next = await fetchSnapshot(databaseUrl());
  writeFileSync(NEXT_SNAPSHOT_PATH, JSON.stringify(next, null, 2) + "\n");
  // Re-read through the validator, exactly as the build will.
  readSnapshotFile(NEXT_SNAPSHOT_PATH);

  const previous = existsSync(FULL_SNAPSHOT_PATH)
    ? readSnapshotFile(FULL_SNAPSHOT_PATH)
    : null;
  const feedId = skipFeedCheck ? null : await latestFeedEpisodeId();
  const blockers = releaseBlockers(previous, next, feedId);
  if (blockers.length > 0) {
    throw new ReleaseError(
      `the snapshot looks wrong:\n  ${blockers.join("\n  ")}`
    );
  }
  console.log(
    `${next.episodes.length} episodes, newest ${next.episodes[0].id}` +
      (feedId === null ? "" : ` (RSS feed newest: ${feedId})`)
  );
  return { next, previous };
}

// 3. Production build of this checkout, from the new snapshot.
function build(): void {
  if (!existsSync(".vercel/project.json")) {
    throw new ReleaseError(
      "this checkout is not linked to the Vercel project; see README, Releasing"
    );
  }
  vercel(["pull", "--yes", "--environment=production"], { stdio: "inherit" });
  rmSync(OUTPUT_DIR, { recursive: true, force: true });
  rmSync("build", { recursive: true, force: true });
  vercel(["build", "--prod"], {
    stdio: "inherit",
    env: { ...process.env, DININGFM_SNAPSHOT: NEXT_SNAPSHOT_PATH },
  });
}

function filesUnder(dir: string): string[] {
  const files: string[] = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isSymbolicLink()) continue;
    if (entry.isDirectory()) files.push(...filesUnder(full));
    else files.push(full);
  }
  return files;
}

function envValues(file: string): [string, string][] {
  if (!existsSync(file)) return [];
  return readFileSync(file, "utf8")
    .split("\n")
    .map((line) => line.match(/^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/))
    .filter((m): m is RegExpMatchArray => m !== null)
    .map((m): [string, string] => [
      m[1],
      m[2].trim().replace(/^(["'])(.*)\1$/, "$2"),
    ])
    .filter(([key, value]) => !PUBLIC_ENV_KEYS.has(key) && value.length >= 12);
}

// Checks the build output before anything leaves this machine.
export function checkOutput(snapshot: Snapshot): void {
  const problems: string[] = [];
  const config = JSON.parse(readFileSync(`${OUTPUT_DIR}/config.json`, "utf8"));
  if (!config.images?.sizes?.length) {
    problems.push("config.json has no images settings (vercel.json images)");
  }
  const home = readFileSync(`${OUTPUT_DIR}/static/index.html`, "utf8");
  if (!home.includes("/_vercel/image?")) {
    problems.push(
      "the home page does not use /_vercel/image (image optimization is off)"
    );
  }

  const newest = snapshot.episodes[0];
  const pages = snapshot.episodes.filter((e) =>
    existsSync(`${OUTPUT_DIR}/static/episodes/${e.id}/index.html`)
  ).length;
  if (pages !== snapshot.episodes.length) {
    problems.push(
      `${pages} of ${snapshot.episodes.length} episode pages were prerendered`
    );
  }
  const sitemap = readFileSync(`${OUTPUT_DIR}/static/sitemap.xml`, "utf8");
  if (!sitemap.includes(`/episodes/${newest.id}<`)) {
    problems.push(`sitemap.xml does not list episode ${newest.id}`);
  }

  // Functions reference project files through filePathMap; those are
  // uploaded too.
  const uploaded = new Set(filesUnder(OUTPUT_DIR));
  for (const file of [...uploaded]) {
    if (path.basename(file) !== ".vc-config.json") continue;
    const functionConfig = JSON.parse(readFileSync(file, "utf8"));
    for (const source of Object.values<string>(
      functionConfig.filePathMap ?? {}
    )) {
      uploaded.add(source);
    }
  }
  for (const file of uploaded) {
    if (file.endsWith(".node")) {
      problems.push(`native module: ${file} (built for this machine)`);
    }
    if (file.startsWith("data/") || file.includes("/data/episodes")) {
      problems.push(`the snapshot is part of a function: ${file}`);
    }
  }

  const secrets = [
    ...envValues(".env"),
    ...envValues(".vercel/.env.production.local"),
  ];
  const leaked = new Set<string>();
  for (const file of uploaded) {
    const content = readFileSync(file, "latin1");
    for (const [key, value] of secrets) {
      if (content.includes(value)) leaked.add(key);
    }
  }
  if (leaked.size > 0) {
    problems.push(
      `values of ${[...leaked].join(", ")} appear in the build output`
    );
  }

  if (problems.length > 0) {
    throw new ReleaseError(
      `the build output is not ready:\n  ${problems.join("\n  ")}`
    );
  }
  console.log(
    `${pages} episode pages, images optimized, ${uploaded.size} files, no secrets found`
  );
}

function summarize(next: Snapshot, previous: Snapshot | null): void {
  const newest = next.episodes[0];
  console.log(`Episodes:       ${next.episodes.length}`);
  console.log(
    `Newest:         ${newest.id}. ${newest.title} (${newest.publishedAt.slice(0, 10)})`
  );
  if (!previous) {
    console.log(
      "Last release:   none recorded on this machine (first release)"
    );
    return;
  }
  const diff = diffSnapshots(previous, next);
  console.log(
    `Last release:   ${previous.episodes.length} episodes, newest ${diff.previousLatestId} (${previous.generatedAt})`
  );
  console.log(`Added:          ${diff.added.join(", ") || "none"}`);
  console.log(`Changed:        ${diff.changed.join(", ") || "none"}`);
}

async function confirm(question: string, word: string): Promise<boolean> {
  const prompt = createInterface({
    input: process.stdin,
    output: process.stdout,
  });
  const answer = await prompt.question(question);
  prompt.close();
  return answer.trim() === word;
}

function writeReleaseMarker(snapshot: Snapshot, commit: string): string {
  const id = randomUUID();
  writeFileSync(
    `${OUTPUT_DIR}/static${RELEASE_MARKER_PATH}`,
    JSON.stringify({
      id,
      commit,
      snapshotGeneratedAt: snapshot.generatedAt,
      episodes: snapshot.episodes.length,
    }) + "\n"
  );
  return id;
}

// The first optimized image on the home page, as the built HTML links it.
function firstImagePath(): string {
  const home = readFileSync(`${OUTPUT_DIR}/static/index.html`, "utf8");
  const match = home.match(/\/_vercel\/image\?[^"' ]+/);
  if (!match) throw new ReleaseError("no /_vercel/image URL on the home page");
  return match[0].replaceAll("&amp;", "&");
}

type Check = {
  path: string;
  status: number;
  contains?: string;
  contentType?: string;
  accept?: string;
};

export function releaseChecks(
  snapshot: Snapshot,
  releaseId: string,
  imagePath: string
): Check[] {
  const newest = snapshot.episodes[0].id;
  return [
    // This very build, not an older deployment (e.g. after a rollback).
    { path: RELEASE_MARKER_PATH, status: 200, contains: `"id":"${releaseId}"` },
    { path: "/", status: 200, contains: `/episodes/${newest}"` },
    {
      path: `/episodes/${newest}`,
      status: 200,
      contains: `${PRODUCTION_URL}/episodes/${newest}"`,
    },
    { path: "/episodes/page/2", status: 200 },
    { path: "/sitemap.xml", status: 200, contains: `/episodes/${newest}<` },
    // Image optimization works on a prebuilt deployment.
    {
      path: imagePath,
      status: 200,
      contentType: "image/webp",
      accept: "image/avif,image/webp,*/*",
    },
    // The function (built on this machine) runs: a redirect and a 404.
    { path: "/feed", status: 302 },
    { path: "/episodes/999999", status: 404 },
  ];
}

export class ProtectedError extends ReleaseError {}

export async function runChecks(
  baseUrl: string,
  checks: Check[]
): Promise<string[]> {
  const failures: string[] = [];
  for (const check of checks) {
    const response = await fetch(`${baseUrl}${check.path}`, {
      redirect: "manual",
      headers: check.accept ? { accept: check.accept } : {},
    });
    const location = response.headers.get("location") ?? "";
    if (
      response.status === 401 ||
      (response.status >= 300 &&
        response.status < 400 &&
        /vercel\.com\/(sso|login)/.test(location))
    ) {
      throw new ProtectedError(
        `${baseUrl} asks for a Vercel login (HTTP ${response.status}): Deployment\n` +
          `Protection covers production deployment URLs, so the staged deployment\n` +
          `cannot be checked. It was not promoted; dining.fm is unchanged. Either\n` +
          `check it yourself (\`npx ${VERCEL_CLI} curl ${baseUrl}/\` sends a bypass\n` +
          `token) and promote it with \`npx ${VERCEL_CLI} promote ${baseUrl}\`, or\n` +
          `turn off protection for production deployment URLs (Vercel → dining-fm →\n` +
          `Settings → Deployment Protection) and run scripts/release again.`
      );
    }
    const contentType = response.headers.get("content-type") ?? "";
    const body = check.contentType ? "" : await response.text();
    const problems: string[] = [];
    if (response.status !== check.status) {
      problems.push(`HTTP ${response.status}, expected ${check.status}`);
    }
    if (check.contains && !body.includes(check.contains)) {
      problems.push(`no ${check.contains}`);
    }
    if (check.contentType && !contentType.startsWith(check.contentType)) {
      problems.push(
        `${contentType || "no content type"}, expected ${check.contentType}`
      );
    }
    if (problems.length > 0) {
      failures.push(`${check.path.slice(0, 60)}: ${problems.join(", ")}`);
    }
  }
  return failures;
}

async function checkSite(
  baseUrl: string,
  checks: Check[],
  attempts: number
): Promise<string[]> {
  let failures: string[] = [];
  for (let attempt = 1; attempt <= attempts; attempt++) {
    failures = await runChecks(baseUrl, checks);
    if (failures.length === 0) {
      console.log(`${baseUrl}: ${checks.length} checks OK`);
      break;
    }
    if (attempt < attempts) {
      await new Promise((resolve) => setTimeout(resolve, 10_000));
    }
  }
  return failures;
}

async function main(args: string[]): Promise<void> {
  const dryRun = args.includes("--dry-run");
  const stagedOnly = args.includes("--staged-only");
  const skipGit = args.includes("--skip-git-check");
  const skipFeed = args.includes("--skip-feed-check");
  if (dryRun && stagedOnly) {
    throw new ReleaseError("use either --dry-run or --staged-only");
  }
  if (skipGit && !dryRun && !stagedOnly) {
    throw new ReleaseError(
      "--skip-git-check is only allowed with --dry-run or --staged-only"
    );
  }

  step("1/6 Checking the checkout");
  const commit = checkGit(skipGit);

  step("2/6 Making the episode snapshot (one database query)");
  const { next, previous } = await makeSnapshot(skipFeed);

  step("3/6 Building for production");
  build();
  checkOutput(next);
  const releaseId = writeReleaseMarker(next, commit);
  const checks = releaseChecks(next, releaseId, firstImagePath());

  step("4/6 Summary");
  summarize(next, previous);
  if (dryRun) {
    console.log(
      `\nDry run: nothing was deployed. The build is in ${OUTPUT_DIR}.`
    );
    return;
  }
  const word = stagedOnly ? "stage" : "release";
  if (
    !(await confirm(
      stagedOnly
        ? `\nType "stage" to upload this as a production deployment without\nmoving dining.fm to it: `
        : `\nType "release" to deploy this to production: `,
      word
    ))
  ) {
    console.log("Not deployed.");
    return;
  }

  step("5/6 Staging a production deployment (dining.fm does not change)");
  // stdout is the deployment URL, or JSON in non-interactive mode; either
  // way it contains the URL.
  const deploymentUrl = vercel([
    "deploy",
    "--prebuilt",
    "--prod",
    "--skip-domain",
  ])
    .match(/https:\/\/[a-z0-9-]+\.vercel\.app/g)
    ?.at(-1);
  if (!deploymentUrl)
    throw new ReleaseError("could not read the deployment URL");
  console.log(`Staged deployment: ${deploymentUrl}`);
  const stagedFailures = await checkSite(deploymentUrl, checks, 3);
  if (stagedFailures.length > 0) {
    throw new ReleaseError(
      `the staged deployment failed its checks, so it was not promoted;\n` +
        `dining.fm is unchanged:\n  ${stagedFailures.join("\n  ")}`
    );
  }
  if (stagedOnly) {
    console.log(
      `\nStaged only: ${deploymentUrl} passed every check and was not promoted.\n` +
        `dining.fm still serves the previous deployment.`
    );
    return;
  }

  step("6/6 Promoting the deployment to dining.fm");
  vercel(["promote", deploymentUrl, "--yes", "--timeout=5m"], {
    stdio: "inherit",
  });
  // Production now serves this snapshot; it is the base of the next release.
  if (existsSync(FULL_SNAPSHOT_PATH)) {
    copyFileSync(FULL_SNAPSHOT_PATH, PREVIOUS_SNAPSHOT_PATH);
  }
  renameSync(NEXT_SNAPSHOT_PATH, FULL_SNAPSHOT_PATH);
  const failures = await checkSite(PRODUCTION_URL, checks, 6);
  if (failures.length > 0) {
    throw new ReleaseError(
      `${PRODUCTION_URL} does not serve the new deployment:\n  ${failures.join("\n  ")}\n` +
        `See \`npx ${VERCEL_CLI} promote status\`. To go back to the previous version,\n` +
        `see README, "Rolling back".`
    );
  }
  console.log("\nReleased.");
}

// import.meta.main needs Node 24.2+; this works on every Node 24.
if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  main(process.argv.slice(2)).catch((error: unknown) => {
    const message = error instanceof Error ? error.message : String(error);
    console.error(`\nrelease: stopped.\n${message}`);
    process.exit(1);
  });
}
