// Must match `images` in vercel.json: any other host, width or quality is
// rejected by /_vercel/image.
const OPTIMIZABLE_ORIGIN = "https://d3t3ozftmdmh3i.cloudfront.net";
const WIDTH_2X = 160;
const WIDTH_3X = 240;
const QUALITY = 75;

function optimizedUrl(url: string, width: number) {
  return `/_vercel/image?url=${encodeURIComponent(url)}&w=${width}&q=${QUALITY}`;
}

/**
 * Returns the src/srcSet for an episode thumbnail (76 CSS px), resized by
 * Vercel Image Optimization. Falls back to the original image where the
 * optimizer is unavailable (local development, unknown hosts).
 */
export function episodeThumbnail(url: string): {
  src: string;
  srcSet?: string;
} {
  // Set in vite.config.ts, only for builds that run on Vercel.
  const isAvailable = import.meta.env.VITE_IMAGE_OPTIMIZATION === "1";
  if (!isAvailable || !url.startsWith(`${OPTIMIZABLE_ORIGIN}/`)) {
    return { src: url };
  }

  const src = optimizedUrl(url, WIDTH_2X);
  return { src, srcSet: `${src} 2x, ${optimizedUrl(url, WIDTH_3X)} 3x` };
}
