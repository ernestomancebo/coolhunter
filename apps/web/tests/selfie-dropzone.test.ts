import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { SelfieDropzone } from "@/components/profile/selfie-dropzone";
import { ERROR_COPY, type StudyUi } from "@/lib/study-flow";

const render = (state: StudyUi) =>
  renderToStaticMarkup(
    createElement(SelfieDropzone, {
      state,
      onFile: () => {},
      onRetake: () => {},
      onUseThisRead: () => {},
    }),
  );

const escape = (text: string) => text.replace(/'/g, "&#x27;");
const EMOJI = /\p{Extended_Pictographic}/u;

describe("selfie dropzone", () => {
  it("waits with a hint, a picker, a camera input and a live status region", () => {
    const html = render({ kind: "idle" });
    expect(html).toContain("Drop a selfie here");
    expect(html).toContain("Never sent to an AI model");
    expect(html).toContain('aria-live="polite"');
    expect(html).toContain('capture="user"');
    expect(html).toContain('accept="image/jpeg,image/png,image/webp,image/heic,image/heif"');
    expect(html.match(/<button/g)!.length).toBeGreaterThanOrEqual(2);
  });

  it("labels the file inputs and keeps them inert unless idle or error", () => {
    expect(render({ kind: "idle" })).toContain('aria-label="Choose a photo"');
    expect(render({ kind: "idle" })).toContain('aria-label="Take a photo"');
    expect(render({ kind: "idle" })).not.toMatch(/<input[^>]*disabled/);
    expect(render({ kind: "error", slug: "too-dark" })).not.toMatch(/<input[^>]*disabled/);
    for (const kind of ["uploading", "measuring", "no_reference"] as const) {
      expect(render({ kind })).toMatch(/<input[^>]*disabled/);
      expect(render({ kind })).toContain('aria-live="polite"');
    }
  });

  it("shows a spinner and a progress bar while measuring", () => {
    const html = render({ kind: "measuring" });
    expect(html).toContain("Measuring your colours");
    expect(html).toContain('role="progressbar"');
  });

  it("shows each error's copy and a retake button", () => {
    for (const slug of Object.keys(ERROR_COPY) as (keyof typeof ERROR_COPY)[]) {
      const html = render({ kind: "error", slug });
      expect(html).toContain(escape(ERROR_COPY[slug].title));
      expect(html).toContain(escape(ERROR_COPY[slug].hint));
      expect(html).toContain("Try another photo");
    }
    expect(render({ kind: "error", slug: "generic" })).toContain("Something went wrong");
  });

  it("offers Retake and Use this read without a white reference", () => {
    const html = render({ kind: "no_reference" });
    expect(html).toContain("white reference");
    expect(html).toContain(">Retake<");
    expect(html).toContain(">Use this read<");
  });

  it("uses no emojis in any state", () => {
    const states: StudyUi[] = [
      { kind: "idle" },
      { kind: "uploading" },
      { kind: "measuring" },
      { kind: "no_reference" },
      { kind: "timed_out" },
      ...(Object.keys(ERROR_COPY) as (keyof typeof ERROR_COPY)[]).map((slug) => ({
        kind: "error" as const,
        slug,
      })),
    ];
    for (const s of states) expect(render(s)).not.toMatch(EMOJI);
  });
});
