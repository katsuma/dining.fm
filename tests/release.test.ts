// @vitest-environment node
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";

import { afterEach, describe, expect, it } from "vitest";

import { readSnapshotFile, SAMPLE_SNAPSHOT_PATH } from "../app/data/snapshot";
import {
  ProtectedError,
  releaseChecks,
  runChecks,
} from "../scripts/release.ts";

const snapshot = readSnapshotFile(SAMPLE_SNAPSHOT_PATH);
const newest = snapshot.episodes[0].id;
const RELEASE_ID = "1234";
const IMAGE = "/_vercel/image?url=x&w=160&q=75";

type Overrides = Partial<
  Record<
    string,
    { status: number; body?: string; headers?: Record<string, string> }
  >
>;

// A deployment that serves this release, with some responses replaced.
function deployment(overrides: Overrides = {}): Promise<string> {
  const pages: Overrides = {
    "/release.json": { status: 200, body: `{"id":"${RELEASE_ID}"}` },
    "/": { status: 200, body: `<a href="/episodes/${newest}">` },
    [`/episodes/${newest}`]: {
      status: 200,
      body: `<link href="https://dining.fm/episodes/${newest}">`,
    },
    "/episodes/page/2": { status: 200 },
    "/sitemap.xml": { status: 200, body: `<loc>/episodes/${newest}</loc>` },
    "/feed": { status: 302, headers: { location: "https://anchor.fm/" } },
    ...overrides,
  };
  server?.close();
  server = createServer((request, response) => {
    if (request.url === IMAGE && !(IMAGE in overrides)) {
      const webp = request.headers.accept?.includes("image/webp");
      response.writeHead(200, {
        "content-type": webp ? "image/webp" : "image/jpeg",
      });
      response.end("img");
      return;
    }
    const page = pages[request.url ?? ""] ?? { status: 404 };
    response.writeHead(page.status, page.headers ?? {});
    response.end(page.body ?? "");
  });
  return new Promise((resolve) =>
    server!.listen(0, "127.0.0.1", () =>
      resolve(`http://127.0.0.1:${(server!.address() as AddressInfo).port}`)
    )
  );
}

let server: Server | undefined;
afterEach(() => {
  server?.close();
  server = undefined;
});

const checks = releaseChecks(snapshot, RELEASE_ID, IMAGE);

describe("release checks of a deployment", () => {
  it("pass when the deployment serves this release", async () => {
    expect(await runChecks(await deployment(), checks)).toEqual([]);
  });

  it("fail when another release is served", async () => {
    const url = await deployment({
      "/release.json": { status: 200, body: `{"id":"older"}` },
    });
    expect(await runChecks(url, checks)).toEqual([
      `/release.json: no "id":"${RELEASE_ID}"`,
    ]);
  });

  it("fail when images are not optimized", async () => {
    const url = await deployment({
      [IMAGE]: { status: 200, headers: { "content-type": "image/jpeg" } },
    });
    const failures = await runChecks(url, checks);
    expect(failures).toHaveLength(1);
    expect(failures[0]).toContain("image/jpeg, expected image/webp");
  });

  it("fail when the function does not answer", async () => {
    const url = await deployment({
      "/feed": { status: 500 },
      "/episodes/999999": { status: 500 },
    });
    expect(await runChecks(url, checks)).toEqual([
      "/feed: HTTP 500, expected 302",
      "/episodes/999999: HTTP 500, expected 404",
    ]);
  });

  it("stop when Deployment Protection asks for a login", async () => {
    const url = await deployment({ "/release.json": { status: 401 } });
    await expect(runChecks(url, checks)).rejects.toThrow(ProtectedError);

    const redirected = await deployment({
      "/release.json": {
        status: 302,
        headers: { location: "https://vercel.com/sso-api?url=x" },
      },
    });
    await expect(runChecks(redirected, checks)).rejects.toThrow(ProtectedError);
  });
});
