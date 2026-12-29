import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { EpisodeCard } from "@/components/EpisodeCard";
import Footer from "@/components/Footer";

describe("decorative icons", () => {
  it("hides footer icons and keeps the link names", () => {
    const { container } = render(<Footer />);

    const icons = container.querySelectorAll("a svg");
    expect(icons).toHaveLength(7);
    icons.forEach((icon) => {
      expect(icon.getAttribute("aria-hidden")).toBe("true");
    });
    expect(screen.getAllByRole("link").map((link) => link.textContent)).toEqual(
      [
        "YouTube",
        "Spotify",
        "Apple Podcast",
        "Amazon Music",
        "X",
        "Threads",
        "Instagram",
      ]
    );
  });

  it("hides the date and duration icons on episode cards", () => {
    const { container } = render(
      <MemoryRouter>
        <EpisodeCard
          episode={{
            id: 42,
            title: "テスト回",
            publishedAt: new Date("2026-03-01T00:00:00.000Z"),
            duration: "00:12:34",
            imageUrl: "https://example.com/episode.png",
          }}
        />
      </MemoryRouter>
    );

    expect(container.querySelectorAll("svg:not([aria-hidden])")).toHaveLength(
      0
    );
  });
});
