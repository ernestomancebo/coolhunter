import { describe, expect, it } from "vitest";
import {
  checkFile,
  ERROR_COPY,
  studyReducer,
  type StudyEvent,
  type StudyUi,
} from "@/lib/study-flow";

const run = (events: StudyEvent[], from: StudyUi = { kind: "idle" }) =>
  events.reduce(studyReducer, from);

describe("studyReducer", () => {
  it("walks idle to uploading to measuring to questions to result to confirmed", () => {
    expect(run([{ type: "picked" }]).kind).toBe("uploading");
    expect(run([{ type: "picked" }, { type: "uploaded" }]).kind).toBe("measuring");
    const read = run([
      { type: "picked" },
      { type: "uploaded" },
      { type: "read", whiteReference: true },
    ]);
    expect(read.kind).toBe("questions");
    const result = run(
      [{ type: "answered", season: "Soft Autumn", palette: ["olive"], neutrals: ["cream"] }],
      read,
    );
    expect(result).toEqual({
      kind: "result",
      season: "Soft Autumn",
      palette: ["olive"],
      neutrals: ["cream"],
    });
    expect(run([{ type: "confirmed" }], result).kind).toBe("confirmed");
  });

  it("shows the too-dark copy and returns to idle on retry", () => {
    const failed = run([
      { type: "picked" },
      { type: "uploaded" },
      { type: "failed", slug: "too-dark" },
    ]);
    expect(failed).toEqual({ kind: "error", slug: "too-dark" });
    expect(ERROR_COPY["too-dark"].title).toBe("That photo is too dark");
    expect(run([{ type: "retake" }], failed).kind).toBe("idle");
  });

  it("offers Retake and Use this read when no white reference was seen", () => {
    const warn = run([
      { type: "picked" },
      { type: "uploaded" },
      { type: "read", whiteReference: false },
    ]);
    expect(warn.kind).toBe("no_reference");
    expect(run([{ type: "use_this_read" }], warn).kind).toBe("questions");
    expect(run([{ type: "retake" }], warn).kind).toBe("idle");
  });

  it("goes to timed_out when the study expired, and a retake starts over", () => {
    const state = run([{ type: "timed_out" }], {
      kind: "result",
      season: "s",
      palette: [],
      neutrals: [],
    });
    expect(state.kind).toBe("timed_out");
    expect(run([{ type: "retake" }], state).kind).toBe("idle");
  });

  it("keeps confirmed terminal: late failures, timeouts and picks are ignored, retake leaves", () => {
    const done: StudyUi = { kind: "confirmed" };
    expect(run([{ type: "failed", slug: "generic" }], done)).toBe(done);
    expect(run([{ type: "timed_out" }], done)).toBe(done);
    expect(run([{ type: "picked" }], done)).toBe(done);
    expect(run([{ type: "retake" }], done).kind).toBe("idle");
  });

  it("goes back from the result to the questions", () => {
    const result: StudyUi = { kind: "result", season: "s", palette: [], neutrals: [] };
    expect(run([{ type: "change_answers" }], result).kind).toBe("questions");
  });

  it("ignores events that do not fit the screen", () => {
    expect(run([{ type: "uploaded" }]).kind).toBe("idle");
    expect(run([{ type: "use_this_read" }]).kind).toBe("idle");
  });
});

describe("checkFile", () => {
  it("stops a PDF and an 11 MB JPEG, and lets a good JPEG through", () => {
    expect(checkFile({ type: "application/pdf", size: 1000 })).toBe("bad-type");
    expect(checkFile({ type: "image/jpeg", size: 11 * 1024 * 1024 })).toBe("too-large");
    expect(checkFile({ type: "image/jpeg", size: 2 * 1024 * 1024 })).toBe("ok");
  });
});

describe("ERROR_COPY", () => {
  it("has a title and a hint for each API problem slug", () => {
    for (const slug of ["too-dark", "no-face-found", "invalid-photo", "photo-too-large"] as const) {
      expect(ERROR_COPY[slug].title.length).toBeGreaterThan(0);
      expect(ERROR_COPY[slug].hint.length).toBeGreaterThan(0);
    }
  });
});
