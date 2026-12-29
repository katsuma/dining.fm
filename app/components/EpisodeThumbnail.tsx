import { useEffect, useRef, useState } from "react";
import { episodeThumbnail } from "@/utils/episodeImage";

type EpisodeThumbnailProps = {
  imageUrl: string;
  alt: string;
  loading: "eager" | "lazy";
};

export const EpisodeThumbnail = ({
  imageUrl,
  alt,
  loading,
}: EpisodeThumbnailProps) => {
  const ref = useRef<HTMLImageElement>(null);
  const [failedUrl, setFailedUrl] = useState<string | null>(null);

  // The image can fail before hydration, when onError is not attached yet.
  useEffect(() => {
    const image = ref.current;
    if (image?.complete && image.naturalWidth === 0) {
      setFailedUrl(imageUrl);
    }
  }, [imageUrl]);

  // Use the original when the resized one fails, e.g. over the Vercel quota.
  const source =
    failedUrl === imageUrl ? { src: imageUrl } : episodeThumbnail(imageUrl);

  return (
    <img
      ref={ref}
      loading={loading}
      {...source}
      alt={alt}
      width={76}
      height={76}
      onError={() => setFailedUrl(imageUrl)}
      className="size-[76px] rounded-[10px] object-cover"
    />
  );
};
