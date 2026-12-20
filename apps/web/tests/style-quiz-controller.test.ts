import { describe, expect, it, vi } from "vitest";
import { ADVANCE_MS, PREVIEW_FAILED, StyleQuizController } from "@/lib/style-quiz-controller";
import { SAVE_FAILED } from "@/lib/profile-edits";
import type { QuizDefinition, StyleResult } from "@/lib/style-quiz";

const opts = (q: string) =>
  ["a", "b", "c", "d"].map((s) => ({
    id: `${q}.${s}`,
    label: s,
    archetype: null,
  }));
const question = (id: string, required: boolean, max = 3) => ({
  id,
  prompt: id,
  required,
  min_choices: required ? 1 : 0,
  max_choices: max,
  options: opts(id),
});
const definition: QuizDefinition = {
  version: 1,
  questions: [
    question("q1", true),
    question("q2", true),
    question("q3", false),
    question("q4", false),
    question("q5", false),
    question("q6", false),
    question("q7", false),
    question("q8", false),
  ],
};
const RESULT: StyleResult = {
  affinities: [],
  primary: ["classic"],
  secondary: [],
  liked: [],
  avoided: [],
};

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function setup(over: Partial<ConstructorParameters<typeof StyleQuizController>[1]> = {}) {
  const deps = {
    preview: vi.fn(async () => RESULT),
    confirm: vi.fn(async () => ({})),
    ...over,
  };
  return { c: new StyleQuizController(definition, deps), deps };
}

/** Picks one option and moves on, through every question to the result. */
async function toResult(c: StyleQuizController) {
  for (const q of definition.questions) {
    if (q.required) c.toggle(q.id, `${q.id}.a`);
  }
  c.toggle("q8", "q8.a");
  for (let i = 0; i < 8; i++) c.next();
  await vi.waitFor(() => expect(c.state.phase).toBe("result"));
}

describe("StyleQuizController picks", () => {
  it("selects, deselects and counts", () => {
    const { c } = setup();
    c.toggle("q1", "q1.a");
    expect(c.state.answers.q1).toEqual(["q1.a"]);
    expect(c.count("q1")).toBe(1);
    c.toggle("q1", "q1.a");
    expect(c.count("q1")).toBe(0);
  });

  it("ignores a pick beyond max_choices", () => {
    const { c } = setup();
    for (const s of ["a", "b", "c", "d"]) c.toggle("q1", `q1.${s}`);
    expect(c.state.answers.q1).toEqual(["q1.a", "q1.b", "q1.c"]);
    expect(c.count("q1")).toBe(3);
  });

  it("notifies subscribers", () => {
    const { c } = setup();
    const seen = vi.fn();
    const off = c.subscribe(seen);
    c.toggle("q1", "q1.a");
    expect(seen).toHaveBeenCalled();
    off();
  });
});

describe("StyleQuizController navigation", () => {
  it("canNext needs one pick on a required question, none on an optional", () => {
    const { c } = setup();
    expect(c.canNext()).toBe(false);
    c.toggle("q1", "q1.a");
    expect(c.canNext()).toBe(true);
    c.next();
    c.toggle("q2", "q2.a");
    c.next();
    expect(c.state.index).toBe(2);
    expect(c.canNext()).toBe(true);
  });

  it("next on a required question with no pick does nothing", () => {
    const { c } = setup();
    c.next();
    expect(c.state.index).toBe(0);
  });

  it("labels the footer button", () => {
    const { c } = setup();
    expect(c.nextLabel()).toBe("Next");
    c.toggle("q1", "q1.a");
    c.next();
    c.toggle("q2", "q2.a");
    c.next();
    expect(c.nextLabel()).toBe("Skip");
    c.toggle("q3", "q3.a");
    expect(c.nextLabel()).toBe("Next");
    c.next();
    c.next();
    c.next();
    c.next();
    c.next();
    expect(c.state.index).toBe(7);
    expect(c.nextLabel()).toBe("Skip");
    c.toggle("q8", "q8.a");
    expect(c.nextLabel()).toBe("Finish");
  });

  it("back from question 1 does nothing; back keeps picks and sets direction", () => {
    const { c } = setup();
    c.back();
    expect(c.state.index).toBe(0);
    c.toggle("q1", "q1.a");
    c.next();
    expect(c.state.direction).toBe(1);
    c.back();
    expect(c.state.index).toBe(0);
    expect(c.state.direction).toBe(-1);
    expect(c.state.answers.q1).toEqual(["q1.a"]);
  });
});

describe("StyleQuizController preview", () => {
  it("previews once on the last question and moves to the result", async () => {
    const { c, deps } = setup();
    await toResult(c);
    expect(deps.preview).toHaveBeenCalledTimes(1);
    expect(c.state.result).toEqual(RESULT);
    expect(c.state.busy).toBe(false);
  });

  it("stays put with an error when the preview fails", async () => {
    const { c } = setup({ preview: vi.fn(async () => Promise.reject(new Error("x"))) });
    c.toggle("q1", "q1.a");
    c.toggle("q2", "q2.a");
    for (let i = 0; i < 8; i++) c.next();
    await vi.waitFor(() => expect(c.state.error).toBe(PREVIEW_FAILED));
    expect(c.state.phase).toBe("question");
    expect(c.state.index).toBe(7);
    expect(c.state.busy).toBe(false);
  });

  it("review returns to question 1 keeping every pick", async () => {
    const { c } = setup();
    await toResult(c);
    const answers = c.state.answers;
    c.review();
    expect(c.state.phase).toBe("question");
    expect(c.state.index).toBe(0);
    expect(c.state.answers).toEqual(answers);
  });
});

describe("StyleQuizController confirm", () => {
  it("saves once even when called twice while busy", async () => {
    const gate = deferred<unknown>();
    const { c, deps } = setup({ confirm: vi.fn(() => gate.promise) });
    await toResult(c);
    c.confirm();
    c.confirm();
    expect(c.state.busy).toBe(true);
    gate.resolve({});
    await vi.waitFor(() => expect(c.state.phase).toBe("saved"));
    expect(deps.confirm).toHaveBeenCalledTimes(1);
    expect(c.state.notice).toBe("Style saved");
    expect(c.state.busy).toBe(false);
  });

  it("keeps the result and sets an error when it fails", async () => {
    const { c } = setup({ confirm: vi.fn(async () => Promise.reject(new Error("x"))) });
    await toResult(c);
    c.confirm();
    await vi.waitFor(() => expect(c.state.error).toBe(SAVE_FAILED));
    expect(c.state.phase).toBe("result");
    expect(c.state.result).toEqual(RESULT);
    expect(c.state.notice).toBeNull();
  });

  it("words a failed preview differently from a failed save", () => {
    expect(PREVIEW_FAILED).not.toBe(SAVE_FAILED);
  });
});

describe("StyleQuizController exit and dispose", () => {
  it("exit sets exited and never confirms", () => {
    const { c, deps } = setup();
    c.toggle("q1", "q1.a");
    c.exit();
    expect(c.state.phase).toBe("exited");
    expect(deps.confirm).not.toHaveBeenCalled();
  });

  it("dispose drops a late preview", async () => {
    const gate = deferred<StyleResult>();
    const { c } = setup({ preview: vi.fn(() => gate.promise) });
    c.toggle("q1", "q1.a");
    c.toggle("q2", "q2.a");
    for (let i = 0; i < 8; i++) c.next();
    c.dispose();
    const before = c.state;
    gate.resolve(RESULT);
    await Promise.resolve();
    await Promise.resolve();
    expect(c.state).toBe(before);
  });

  it("stays exited when a pending preview resolves or fails after exit", async () => {
    for (const settle of ["resolve", "reject"] as const) {
      const gate = deferred<StyleResult>();
      const { c } = setup({ preview: vi.fn(() => gate.promise) });
      c.toggle("q1", "q1.a");
      c.toggle("q2", "q2.a");
      for (let i = 0; i < 8; i++) c.next();
      c.exit();
      const before = c.state;
      if (settle === "resolve") gate.resolve(RESULT);
      else gate.reject(new Error("x"));
      await Promise.resolve();
      await Promise.resolve();
      expect(c.state).toBe(before);
      expect(c.state.phase).toBe("exited");
      expect(c.state.error).toBeNull();
    }
  });

  it("stays exited when a confirm resolves or fails after exit", async () => {
    for (const settle of ["resolve", "reject"] as const) {
      const gate = deferred<unknown>();
      const { c } = setup({ confirm: vi.fn(() => gate.promise) });
      await toResult(c);
      c.confirm();
      c.exit();
      const before = c.state;
      if (settle === "resolve") gate.resolve({});
      else gate.reject(new Error("x"));
      await Promise.resolve();
      await Promise.resolve();
      expect(c.state).toBe(before);
      expect(c.state.phase).toBe("exited");
      expect(c.state.notice).toBeNull();
      expect(c.state.error).toBeNull();
    }
  });
});

describe("StyleQuizController liked and avoided picks", () => {
  const opt = (id: string) => ({ id, label: id, archetype: null });
  const mixed: QuizDefinition = {
    version: 1,
    questions: [
      {
        id: "silhouette",
        prompt: "s",
        required: true,
        min_choices: 1,
        max_choices: 3,
        options: [opt("silhouette.flared"), opt("silhouette.slim")],
      },
      {
        id: "colours",
        prompt: "c",
        required: false,
        min_choices: 0,
        max_choices: 3,
        options: [opt("colours.pastel"), opt("colours.black")],
      },
      {
        id: "avoid",
        prompt: "a",
        required: false,
        min_choices: 0,
        max_choices: 3,
        options: [
          opt("colours.pastel"),
          opt("colours.black"),
          opt("silhouette.flared"),
          opt("silhouette.slim"),
        ],
      },
    ],
  };
  const make = () =>
    new StyleQuizController(mixed, {
      preview: vi.fn(async () => RESULT),
      confirm: vi.fn(async () => ({})),
    });

  it("drops a colour from avoid when it is liked afterwards", () => {
    const c = make();
    c.toggle("avoid", "colours.pastel");
    expect(c.state.answers.avoid).toEqual(["colours.pastel"]);
    c.toggle("colours", "colours.pastel");
    expect(c.state.answers.avoid).toEqual([]);
    expect(c.state.answers.colours).toEqual(["colours.pastel"]);
  });

  it("drops a silhouette from avoid when it is liked afterwards", () => {
    const c = make();
    c.toggle("avoid", "silhouette.flared");
    c.toggle("silhouette", "silhouette.flared");
    expect(c.state.answers.avoid).toEqual([]);
    expect(c.state.answers.silhouette).toEqual(["silhouette.flared"]);
  });

  it("leaves avoid alone when the liked option is not in it", () => {
    const c = make();
    c.toggle("avoid", "colours.black");
    c.toggle("colours", "colours.pastel");
    expect(c.state.answers.avoid).toEqual(["colours.black"]);
  });

  it("ignores an avoid pick for an option liked elsewhere", () => {
    const c = make();
    c.toggle("colours", "colours.pastel");
    c.toggle("avoid", "colours.pastel");
    expect(c.state.answers.avoid ?? []).toEqual([]);
    expect(c.count("avoid")).toBe(0);
  });
});

describe("moving on by itself", () => {
  const fill = (c: StyleQuizController, q: string, n = 3) =>
    ["a", "b", "c"].slice(0, n).forEach((s) => c.toggle(q, `${q}.${s}`));

  it("moves to the next question a beat after the last allowed pick", async () => {
    vi.useFakeTimers();
    try {
      const { c } = setup();
      fill(c, "q1", 2);
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 2);
      expect(c.state.index).toBe(0);
      c.toggle("q1", "q1.c");
      await vi.advanceTimersByTimeAsync(ADVANCE_MS - 1);
      expect(c.state.index).toBe(0);
      await vi.advanceTimersByTimeAsync(1);
      expect(c.state.index).toBe(1);
      expect(c.state.direction).toBe(1);
      c.dispose();
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not move on when a pick is taken back, or the shopper goes back or exits first", async () => {
    vi.useFakeTimers();
    try {
      const { c } = setup();
      fill(c, "q1");
      c.toggle("q1", "q1.c");
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 2);
      expect(c.state.index).toBe(0);
      c.toggle("q1", "q1.c");
      c.next();
      expect(c.state.index).toBe(1);
      fill(c, "q2");
      c.back();
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 2);
      expect(c.state.index).toBe(0);
      c.next();
      c.next();
      fill(c, "q3");
      c.exit();
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 2);
      expect(c.state.phase).toBe("exited");
      expect(c.state.index).toBe(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("arriving at a full question by Back does not move on again", async () => {
    vi.useFakeTimers();
    try {
      const { c } = setup();
      fill(c, "q1");
      await vi.advanceTimersByTimeAsync(ADVANCE_MS);
      expect(c.state.index).toBe(1);
      c.back();
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 3);
      expect(c.state.index).toBe(0);
      c.dispose();
    } finally {
      vi.useRealTimers();
    }
  });

  it("never finishes the quiz by itself from the last question", async () => {
    vi.useFakeTimers();
    try {
      const { c, deps: d } = setup();
      for (let i = 0; i < 7; i++) {
        fill(c, `q${i + 1}`, i < 2 ? 3 : 0);
        c.next();
      }
      expect(c.state.index).toBe(7);
      fill(c, "q8");
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 3);
      expect(c.state.phase).toBe("question");
      expect(d.preview).not.toHaveBeenCalled();
      c.dispose();
    } finally {
      vi.useRealTimers();
    }
  });

  it("a disposed quiz does not move on", async () => {
    vi.useFakeTimers();
    try {
      const { c } = setup();
      fill(c, "q1");
      c.dispose();
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 2);
      expect(c.state.index).toBe(0);
    } finally {
      vi.useRealTimers();
    }
  });
});
