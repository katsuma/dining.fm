import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { EpisodeThumbnail } from "@/components/EpisodeThumbnail";
import { episodeThumbnail } from "@/utils/episodeImage";
import vercelConfig from "../vercel.json";

const imageUrl = "https://d3t3ozftmdmh3i.cloudfront.net/staging/a/b.jpg";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("episodeThumbnail", () => {
  it("returns the original image when the optimizer is unavailable", () => {
    expect(episodeThumbnail(imageUrl)).toEqual({ src: imageUrl });
  });

  it("returns the original image for hosts that are not allowed", () => {
    vi.stubEnv("VITE_IMAGE_OPTIMIZATION", "1");
    const url = "https://example.com/episode.png";
    expect(episodeThumbnail(url)).toEqual({ src: url });
  });

  it("only requests hosts, widths and qualities allowed in vercel.json", () => {
    vi.stubEnv("VITE_IMAGE_OPTIMIZATION", "1");
    const { images } = vercelConfig;
    const { src, srcSet } = episodeThumbnail(imageUrl);
    const urls = [src, ...srcSet!.split(", ").map((s) => s.split(" ")[0])];

    expect(urls).toHaveLength(3);
    for (const url of urls) {
      const { pathname, searchParams } = new URL(url, "https://dining.fm");
      expect(pathname).toBe("/_vercel/image");
      expect(searchParams.get("url")).toBe(imageUrl);
      expect(images.sizes).toContain(Number(searchParams.get("w")));
      expect(images.qualities).toContain(Number(searchParams.get("q")));
    }
    expect(images.remotePatterns.map((p) => p.hostname)).toContain(
      new URL(imageUrl).hostname
    );
  });
});

describe("EpisodeThumbnail", () => {
  it("falls back to the original image when the resized one fails", () => {
    vi.stubEnv("VITE_IMAGE_OPTIMIZATION", "1");
    render(<EpisodeThumbnail imageUrl={imageUrl} alt="ep" loading="lazy" />);
    const image = screen.getByAltText("ep");
    expect(image.getAttribute("src")).toContain("/_vercel/image");

    fireEvent.error(image);

    expect(image.getAttribute("src")).toBe(imageUrl);
    expect(image.hasAttribute("srcset")).toBe(false);
  });

  it("falls back when the image already failed before hydration", () => {
    vi.stubEnv("VITE_IMAGE_OPTIMIZATION", "1");
    vi.spyOn(HTMLImageElement.prototype, "complete", "get").mockReturnValue(
      true
    );
    render(<EpisodeThumbnail imageUrl={imageUrl} alt="ep" loading="eager" />);
    expect(screen.getByAltText("ep").getAttribute("src")).toBe(imageUrl);
  });
});
