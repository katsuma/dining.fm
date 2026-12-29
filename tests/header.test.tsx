import { readFileSync } from "node:fs";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, it } from "vitest";
import Header from "@/components/Header";

it("reserves the space the logo needs, so the page does not shift when it loads", () => {
  render(
    <MemoryRouter>
      <Header />
    </MemoryRouter>
  );
  const logo = screen.getByAltText("dining.fm");
  const width = Number(logo.getAttribute("width"));
  const height = Number(logo.getAttribute("height"));

  const svg = readFileSync("public/logo.svg", "utf8");
  const viewBox = /viewBox="([^"]+)"/.exec(svg)?.[1].split(" ").map(Number);
  const [, , svgWidth, svgHeight] = viewBox ?? [];

  expect(Math.abs((width * svgHeight) / svgWidth - height)).toBeLessThan(1);
});
