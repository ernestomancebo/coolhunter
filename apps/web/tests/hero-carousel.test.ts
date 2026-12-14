import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { HeroCarousel } from "@/components/landing/hero-carousel";
import { LANDING_IMAGES } from "@/lib/landing-images";

describe("hero carousel", () => {
  // the photos are already sized WebP, and the deployment serves no /_next/image
  it("loads each photo straight from /landing, not through the image resizer", () => {
    const html = renderToStaticMarkup(
      createElement(HeroCarousel, { images: LANDING_IMAGES.slice(0, 2) }),
    );
    expect(html).toContain('src="/landing/a.webp"');
    expect(html).not.toContain("/_next/image");
  });
});
