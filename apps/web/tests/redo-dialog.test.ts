import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { RedoStudyPanel } from "@/components/profile/redo-study-panel";
import { RedoSession, redoStep } from "@/lib/redo-session";
import type { ColourStudy } from "@/lib/use-colour-study";
import type { StudyUi } from "@/lib/study-flow";

function deferred<T = void>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}
const tick = () => new Promise((r) => setTimeout(r, 0));

function session(refresh: () => Promise<void> = async () => {}) {
  const discard = vi.fn(async () => {});
  const close = vi.fn();
  const refreshFn = vi.fn(refresh);
  return {
    s: new RedoSession({ discard, refresh: refreshFn, close }),
    discard,
    close,
    refresh: refreshFn,
  };
}

describe("redoStep", () => {
  it("maps the study screens to Selfie, Questions and Confirm", () => {
    expect(redoStep("idle")).toBe("selfie");
    expect(redoStep("measuring")).toBe("selfie");
    expect(redoStep("error")).toBe("selfie");
    expect(redoStep("no_reference")).toBe("selfie");
    expect(redoStep("timed_out")).toBe("selfie");
    expect(redoStep("questions")).toBe("questions");
    expect(redoStep("result")).toBe("confirm");
    expect(redoStep("confirmed")).toBe("confirm");
  });
});

describe("RedoSession with a confirm in flight", () => {
  it("ignores every close until the confirm settles, then refreshes once and closes once", async () => {
    const gate = deferred();
    const { s, discard, close, refresh } = session(() => gate.promise);
    s.requestConfirm();
    s.close("result");
    s.close("result");
    expect(discard).not.toHaveBeenCalled();
    expect(close).not.toHaveBeenCalled();
    void s.confirmed();
    expect(refresh).toHaveBeenCalledTimes(1);
    gate.resolve();
    await tick();
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(close).toHaveBeenCalledTimes(1);
    expect(discard).not.toHaveBeenCalled();
  });

  it("lets the user close (and discard once) after the confirm failed", () => {
    const { s, discard, close } = session();
    s.requestConfirm();
    s.confirmFailed();
    s.close("error");
    s.close("error");
    expect(discard).toHaveBeenCalledTimes(1);
    expect(close).toHaveBeenCalledTimes(1);
  });

  it("closes in the result screen with no confirm pending by discarding once", () => {
    const { s, discard } = session();
    s.close("result");
    s.close("result");
    expect(discard).toHaveBeenCalledTimes(1);
  });
});

describe("RedoSession", () => {
  it("discards the open study once when closed mid-study, however often it is closed", () => {
    const { s, discard, close } = session();
    s.close("questions");
    s.close("questions");
    expect(discard).toHaveBeenCalledTimes(1);
    expect(close).toHaveBeenCalledTimes(1);
  });

  it("discards for every screen that holds a study, but not for the untouched first screen", () => {
    for (const kind of [
      "uploading",
      "measuring",
      "error",
      "no_reference",
      "questions",
      "result",
      "timed_out",
    ] as const) {
      const { s, discard } = session();
      s.close(kind);
      expect(discard, kind).toHaveBeenCalledTimes(1);
    }
    for (const kind of ["idle", "confirmed"] as const) {
      const { s, discard } = session();
      s.close(kind);
      expect(discard, kind).not.toHaveBeenCalled();
    }
  });

  it("never refreshes the profile when closed without confirming", () => {
    const { s, refresh } = session();
    s.close("result");
    expect(refresh).not.toHaveBeenCalled();
  });

  it("refreshes the profile once on confirm, however often it is told, then closes once", async () => {
    const gate = deferred();
    const { s, refresh, close } = session(() => gate.promise);
    void s.confirmed();
    void s.confirmed();
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(close).not.toHaveBeenCalled();
    gate.resolve();
    await tick();
    expect(close).toHaveBeenCalledTimes(1);
  });

  it("does not close twice when the dialog was closed before the refresh settled, and does not discard", async () => {
    const gate = deferred();
    const { s, close, discard } = session(() => gate.promise);
    void s.confirmed();
    s.close("confirmed");
    gate.resolve();
    await tick();
    expect(close).toHaveBeenCalledTimes(1);
    expect(discard).not.toHaveBeenCalled();
  });

  it("closes after a failed refresh too, and ignores confirm once closed", async () => {
    const { s, close, refresh } = session(async () => {
      throw new Error("down");
    });
    await s.confirmed();
    expect(close).toHaveBeenCalledTimes(1);
    await s.confirmed();
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("ignores a confirm that arrives after close", async () => {
    const { s, refresh } = session();
    s.close("result");
    await s.confirmed();
    expect(refresh).not.toHaveBeenCalled();
  });
});

const study = (state: StudyUi): ColourStudy => ({
  state,
  chooseFile: async () => {},
  useThisRead: () => {},
  answer: async () => {},
  confirm: async () => {},
  retake: () => {},
  changeAnswers: () => {},
  discard: async () => {},
});
const panel = (
  state: StudyUi,
  saved: { season: string; palette: string[]; neutrals: string[] } | null = {
    season: "Soft Autumn",
    palette: ["olive"],
    neutrals: ["cream"],
  },
) =>
  renderToStaticMarkup(
    createElement(RedoStudyPanel, { study: study(state), saved, onClose: () => {} }),
  );

describe("redo study panel markup", () => {
  it("is a labelled modal dialog titled Redo colour study", () => {
    const html = panel({ kind: "idle" });
    expect(html).toMatch(/role="dialog"/);
    expect(html).toMatch(/aria-modal="true"/);
    const labelledBy = /aria-labelledby="([^"]+)"/.exec(html)![1]!;
    expect(html).toMatch(
      new RegExp(`<h2[^>]*id="${labelledBy.replace(/:/g, "\\:")}"[^>]*>Redo colour study<`),
    );
  });

  it("shows the three steps and marks the current one", () => {
    const html = panel({ kind: "questions" });
    for (const label of ["Selfie", "Questions", "Confirm"]) expect(html).toContain(`>${label}<`);
    expect(html.match(/aria-current="step"/g)).toHaveLength(1);
    expect(html).toMatch(/aria-current="step"[^>]*>Questions</);
  });

  it("says the current season stays until confirmed, and offers to keep it at the confirm step", () => {
    const idle = panel({ kind: "idle" });
    expect(idle).toContain("Soft Autumn");
    expect(idle).toContain("stays");
    expect(idle).not.toContain("Keep my current season");
    const result = panel({
      kind: "result",
      season: "Deep Winter",
      palette: ["navy"],
      neutrals: ["charcoal"],
    });
    expect(result).toContain(">Keep my current season<");
    expect(result).toContain(">Yes, that&#x27;s me<");
  });

  it("has a Cancel and a Close control on every step", () => {
    const html = panel({ kind: "idle" });
    expect(html).toContain(">Cancel<");
    expect(html).toContain('aria-label="Close"');
  });

  it("titles the dialog Start colour study when no season is saved", () => {
    expect(panel({ kind: "idle" }, null)).toContain(">Start colour study<");
  });

  it("does not offer to keep a season when there is none", () => {
    expect(
      panel({ kind: "result", season: "Deep Winter", palette: [], neutrals: [] }, null),
    ).not.toContain("Keep my current season");
  });
});
