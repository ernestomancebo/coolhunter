"use client";

import Image from "next/image";
import { useEffect, useState, useSyncExternalStore } from "react";
import { isMoving, nextSlide, SLIDE_MS, showsPauseButton } from "@/lib/carousel";
import { LANDING_IMAGES, type LandingImage, PLACEHOLDER_GRADIENTS } from "@/lib/landing-images";

const REDUCED_MOTION = "(prefers-reduced-motion: reduce)";

function subscribeReducedMotion(change: () => void): () => void {
  const query = window.matchMedia(REDUCED_MOTION);
  query.addEventListener("change", change);
  return () => query.removeEventListener("change", change);
}

function subscribeVisibility(change: () => void): () => void {
  document.addEventListener("visibilitychange", change);
  return () => document.removeEventListener("visibilitychange", change);
}

/** Whether the visitor asked for less motion; on the server, assume they did (no motion before hydration). */
function usePrefersReducedMotion(): boolean {
  return useSyncExternalStore(
    subscribeReducedMotion,
    () => window.matchMedia(REDUCED_MOTION).matches,
    () => true,
  );
}

/** Whether the tab is visible: the carousel rests while it is hidden. */
function usePageVisible(): boolean {
  return useSyncExternalStore(
    subscribeVisibility,
    () => document.visibilityState === "visible",
    () => true,
  );
}

type Props = {
  images?: readonly LandingImage[];
  /** Where the photo sits from its breakpoint up; the default is the right 58%. */
  placement?: string;
};

/**
 * Full-bleed background photos that crossfade every 6 seconds. Decorative: the
 * photos carry no alt text. A pause button stops the motion (WCAG 2.2.2); with
 * reduced motion, or a hidden tab, it rests on the current photo.
 */
export function HeroCarousel({ images = LANDING_IMAGES, placement = "lg:left-[42%]" }: Props) {
  const count = images.length > 0 ? images.length : PLACEHOLDER_GRADIENTS.length;
  const [current, setCurrent] = useState(0);
  const [paused, setPaused] = useState(false);
  const reduced = usePrefersReducedMotion();
  const visible = usePageVisible();
  const moving = isMoving({ paused, reducedMotion: reduced, pageVisible: visible, count });

  useEffect(() => {
    if (!moving) return;
    const timer = window.setInterval(
      () => setCurrent((index) => nextSlide(index, count)),
      SLIDE_MS,
    );
    return () => window.clearInterval(timer);
  }, [moving, count]);

  return (
    <div className={`absolute inset-0 -z-10 overflow-hidden bg-black ${placement}`}>
      {images.length > 0
        ? images.map((image, index) => (
            <Image
              key={image.src}
              src={image.src}
              alt=""
              fill
              sizes="100vw"
              // already 1920 px WebP from `just shopper::landing-webp`; the
              // deployment sends every path to the web service, so /_next/image 404s
              unoptimized
              priority={index === 0}
              loading={index === 0 ? undefined : "lazy"}
              data-slide={index}
              data-active={index === current}
              className="object-cover transition-opacity duration-[1500ms] ease-in-out motion-reduce:transition-none"
              style={{ objectPosition: image.position, opacity: index === current ? 1 : 0 }}
            />
          ))
        : PLACEHOLDER_GRADIENTS.map((gradient, index) => (
            <div
              key={gradient}
              data-slide={index}
              data-active={index === current}
              className="absolute inset-0 transition-opacity duration-[1500ms] ease-in-out motion-reduce:transition-none"
              style={{ backgroundImage: gradient, opacity: index === current ? 1 : 0 }}
            />
          ))}
      {/* keeps white text at AA contrast over any photo */}
      <div className="absolute inset-0 bg-gradient-to-t from-black/80 via-black/45 to-black/30 lg:hidden" />
      {/* from lg the text sits beside the photo: fade its left edge into the panel */}
      <div className="absolute inset-y-0 left-0 hidden w-1/3 bg-gradient-to-r from-black to-transparent lg:block" />
      {showsPauseButton(reduced, count) && (
        <button
          type="button"
          onClick={() => setPaused((value) => !value)}
          aria-pressed={paused}
          className="absolute right-4 bottom-4 rounded-full bg-black/50 px-3 py-1.5 text-xs font-medium text-white backdrop-blur hover:bg-black/70 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
        >
          {paused ? "Play background" : "Pause background"}
        </button>
      )}
    </div>
  );
}
