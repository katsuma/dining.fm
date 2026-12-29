import { Link, href } from "react-router";
import { CirclePlay } from "lucide-react";
import type { Episode } from "@/types/episode";
import { PublishedDate } from "@/utils/PublishedDate";
import { IoCalendarOutline } from "react-icons/io5";
import { FaRegClock } from "react-icons/fa";
import { Duration } from "@/utils/Duration";
import { EpisodeThumbnail } from "@/components/EpisodeThumbnail";

type EpisodeCardEpisode = Pick<
  Episode,
  "id" | "title" | "publishedAt" | "duration" | "imageUrl"
>;

type EpisodeCardProps = {
  episode: EpisodeCardEpisode;
  /** Use "eager" only for cards visible in the first viewport. */
  imageLoading?: "eager" | "lazy";
};

export const EpisodeCard = ({
  episode,
  imageLoading = "lazy",
}: EpisodeCardProps) => (
  <Link
    to={href("/episodes/:id", { id: String(episode.id) })}
    className="block border-b-0 no-underline"
  >
    <div className="group flex items-start gap-4 bg-white border-2 border-black rounded-(--card-radius) p-4 transition-all duration-200 hover:bg-episode-hover-bg hover:shadow-(--card-shadow) hover:mt-[-5px] hover:mb-[5px]">
      <div className="relative shrink-0">
        <EpisodeThumbnail
          imageUrl={episode.imageUrl}
          alt={episode.title}
          loading={imageLoading}
        />
        <div className="absolute inset-0 flex items-center justify-center rounded-[10px] bg-black/20 opacity-0 transition-opacity duration-200 group-hover:opacity-100">
          <CirclePlay className="size-[30px] text-white drop-shadow-md" />
        </div>
      </div>
      <div className="flex flex-col justify-between min-w-0">
        <p className="font-heading text-[16px] font-bold text-black-primary tracking-[-0.45px] leading-normal mb-1">
          <span className="font-numeric text-[15px] font-bold">
            {episode.id}.
          </span>{" "}
          {episode.title}
        </p>
        <div className="flex items-center space-x-4">
          <p className="flex items-center gap-1 font-numeric font-normal text-[14px] text-black tracking-[-0.42px]">
            <IoCalendarOutline className="size-4" aria-hidden="true" />
            {PublishedDate.parse(new Date(episode.publishedAt).toISOString())}
          </p>
          <p className="flex items-center gap-1 font-numeric font-normal text-[14px] text-black tracking-[-0.42px]">
            <FaRegClock className="size-4" aria-hidden="true" />
            {Duration.parse(episode.duration)}
          </p>
        </div>
      </div>
    </div>
  </Link>
);
