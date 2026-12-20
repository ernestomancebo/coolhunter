import { describe, expect, it, vi } from "vitest";
import {
  ADVANCE_MS,
  FragranceQuizController,
  SEARCH_DEBOUNCE_MS,
  SEARCH_LIMIT,
  SEARCH_WINDOW_MS,
} from "@/lib/fragrance-quiz-controller";
import { definition, perfume, result } from "./fragrance-quiz-fixture";

function setup() {
  const deps = {
    searchFavorites: vi.fn(async () => [perfume]),
    preview: vi.fn(async () => result),
    confirm: vi.fn(async () => undefined),
  };
  return { c: new FragranceQuizController(definition, deps), deps };
}
it("skips favourites, requires a selection, caps at three and treats unsure exclusively", () => {
  const { c } = setup();
  expect(c.canNext()).toBe(true);
  c.next();
  expect(c.canNext()).toBe(false);
  for (const id of ["fruit", "woods", "floral", "citrus"]) c.toggle("notes", id);
  expect(c.state.answers.notes).toEqual(["fruit", "woods", "floral"]);
  c.toggle("notes", "unsure");
  expect(c.state.answers.notes).toEqual(["unsure"]);
  c.toggle("notes", "fruit");
  expect(c.state.answers.notes).toEqual(["fruit"]);
  c.next();
  c.back();
  expect(c.state.index).toBe(1);
});
it("prevents conflicts and makes fragrance-free exclusive", () => {
  const { c } = setup();
  c.toggle("notes", "fruit");
  c.toggle("avoids", "fruit");
  expect(c.state.answers.avoids).toEqual([]);
  c.toggle("avoids", "woods");
  c.toggle("notes", "woods");
  expect(c.state.answers.avoids).toEqual([]);
  c.toggle("notes", "woods");
  c.toggle("avoids", "no-fragrance");
  c.toggle("avoids", "woods");
  expect(c.state.answers.avoids).toEqual(["woods"]);
});
it("deduplicates a provider record while allowing distinct concentrations and custom names", () => {
  const { c } = setup();
  c.selectFavorite(perfume);
  c.selectFavorite(perfume);
  c.selectFavorite({ ...perfume, id: "example-edp", concentration: "Eau de parfum" });
  c.search("Unknown perfume");
  c.addCustomFavorite();
  expect(c.state.answers.favourites).toHaveLength(3);
  expect(c.state.answers.favourites[2]).toEqual({ provider_id: null, label: "Unknown perfume" });
  c.dispose();
});
it("ignores stale search responses", async () => {
  vi.useFakeTimers();
  try {
    const { c, deps } = setup();
    let settle!: (v: (typeof perfume)[]) => void;
    deps.searchFavorites.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          settle = resolve;
        }),
    );
    c.search("first");
    await vi.advanceTimersByTimeAsync(SEARCH_DEBOUNCE_MS);
    c.search("second");
    await vi.advanceTimersByTimeAsync(SEARCH_DEBOUNCE_MS);
    settle([{ ...perfume, id: "old" }]);
    await Promise.resolve();
    expect(c.state.searchResults).toEqual([perfume]);
    c.search("s");
    expect(c.state.searchResults).toEqual([]);
    c.dispose();
  } finally {
    vi.useRealTimers();
  }
});
it("previews, reviews, and saves only once; unavailable matches do not prevent saving", async () => {
  const { c, deps } = setup();
  deps.preview.mockResolvedValue({ ...result, availability: "unavailable", matches: [] });
  for (const q of definition.questions) {
    if (q.min_choices) c.toggle(q.id, q.options[0]!.id);
    c.next();
  }
  await vi.waitFor(() => expect(c.state.phase).toBe("result"));
  c.review();
  expect(c.state.index).toBe(0);
  for (let i = 0; i < definition.questions.length; i++) c.next();
  await vi.waitFor(() => expect(c.state.phase).toBe("result"));
  c.confirm();
  c.confirm();
  await vi.waitFor(() => expect(c.state.phase).toBe("saved"));
  expect(deps.confirm).toHaveBeenCalledTimes(1);
});

it("keeps the draft after preview and save failure and permits retry", async () => {
  const { c, deps } = setup();
  deps.preview.mockRejectedValueOnce(new Error("offline"));
  deps.confirm.mockRejectedValueOnce(new Error("offline"));
  for (const q of definition.questions) {
    if (q.min_choices) c.toggle(q.id, q.options[0]!.id);
    c.next();
  }
  await vi.waitFor(() => expect(c.state.error).toContain("Try again"));
  expect(c.state.phase).toBe("question");
  expect(c.state.answers.notes).toEqual(["fruit"]);
  c.next();
  await vi.waitFor(() => expect(c.state.phase).toBe("result"));
  c.confirm();
  await vi.waitFor(() => expect(c.state.error).not.toBeNull());
  expect(c.state.phase).toBe("result");
  c.confirm();
  await vi.waitFor(() => expect(c.state.phase).toBe("saved"));
});
it("discards a delayed preview when disposed", async () => {
  const { c, deps } = setup();
  let settle!: (v: typeof result) => void;
  deps.preview.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        settle = resolve;
      }),
  );
  for (const q of definition.questions) {
    if (q.min_choices) c.toggle(q.id, q.options[0]!.id);
    c.next();
  }
  expect(c.state.busy).toBe(true);
  c.dispose();
  settle(result);
  await Promise.resolve();
  expect(c.state.phase).toBe("question");
  expect(deps.confirm).not.toHaveBeenCalled();
});
it("treats custom names that differ only by case, accents or spacing as duplicates", () => {
  const { c } = setup();
  c.search("Terre d'Hermès");
  c.addCustomFavorite();
  expect(c.state.query).toBe("");
  c.search("terre d'hermes  ");
  c.addCustomFavorite();
  expect(c.state.answers.favourites).toHaveLength(1);
  expect(c.state.error).toBe("That fragrance is already in your list.");
  expect(c.state.query).toBe("terre d'hermes  ");
  c.dispose();
});
it("keeps the typed query when a custom name is refused at three favourites", () => {
  const { c } = setup();
  for (const name of ["One", "Two", "Three"]) {
    c.search(name);
    c.addCustomFavorite();
  }
  c.search("Fourth");
  c.addCustomFavorite();
  expect(c.state.answers.favourites).toHaveLength(3);
  expect(c.state.query).toBe("Fourth");
  c.dispose();
});

it("waits 0.6 seconds after the last keystroke before searching", async () => {
  vi.useFakeTimers();
  try {
    const { c, deps } = setup();
    expect(SEARCH_DEBOUNCE_MS).toBe(600);
    c.search("te");
    await vi.advanceTimersByTimeAsync(500);
    c.search("ter");
    await vi.advanceTimersByTimeAsync(599);
    expect(deps.searchFavorites).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(deps.searchFavorites).toHaveBeenCalledTimes(1);
    expect(deps.searchFavorites).toHaveBeenCalledWith("ter");
    c.dispose();
  } finally {
    vi.useRealTimers();
  }
});
it("holds the ninth search until the minute is up, then starts a fresh minute", async () => {
  vi.useFakeTimers();
  try {
    const { c, deps } = setup();
    expect(SEARCH_LIMIT).toBe(8);
    const type = async (q: string) => {
      c.search(q);
      await vi.advanceTimersByTimeAsync(SEARCH_DEBOUNCE_MS);
    };
    for (let i = 0; i < 8; i++) await type(`query ${i}`);
    expect(deps.searchFavorites).toHaveBeenCalledTimes(8);
    await type("query nine");
    expect(deps.searchFavorites).toHaveBeenCalledTimes(8);
    expect(c.state.searching).toBe(true);
    await vi.advanceTimersByTimeAsync(SEARCH_WINDOW_MS - 8 * SEARCH_DEBOUNCE_MS - 1);
    expect(deps.searchFavorites).toHaveBeenCalledTimes(8);
    await vi.advanceTimersByTimeAsync(1);
    expect(deps.searchFavorites).toHaveBeenCalledTimes(9);
    expect(deps.searchFavorites).toHaveBeenLastCalledWith("query nine");
    // The new minute began with the ninth search: seven more go straight out.
    for (let i = 0; i < 7; i++) await type(`again ${i}`);
    expect(deps.searchFavorites).toHaveBeenCalledTimes(16);
    c.dispose();
  } finally {
    vi.useRealTimers();
  }
});
it("a held search is replaced when the shopper keeps typing", async () => {
  vi.useFakeTimers();
  try {
    const { c, deps } = setup();
    for (let i = 0; i < 8; i++) {
      c.search(`query ${i}`);
      await vi.advanceTimersByTimeAsync(SEARCH_DEBOUNCE_MS);
    }
    c.search("held one");
    await vi.advanceTimersByTimeAsync(SEARCH_DEBOUNCE_MS);
    c.search("held two");
    await vi.advanceTimersByTimeAsync(SEARCH_WINDOW_MS + SEARCH_DEBOUNCE_MS);
    expect(deps.searchFavorites).toHaveBeenCalledTimes(9);
    expect(deps.searchFavorites).toHaveBeenLastCalledWith("held two");
    c.dispose();
  } finally {
    vi.useRealTimers();
  }
});

it("clears an unfinished favourite search before reviewing answers", async () => {
  const { c, deps } = setup();
  deps.searchFavorites.mockImplementationOnce(() => new Promise(() => {}));
  c.search("pending");
  for (const q of definition.questions) {
    if (q.min_choices) c.toggle(q.id, q.options[0]!.id);
    c.next();
  }
  await vi.waitFor(() => expect(c.state.phase).toBe("result"));
  c.review();
  expect(c.state.index).toBe(0);
  expect(c.state.searching).toBe(false);
  c.dispose();
});

describe("moving on by itself", () => {
  async function onNotes() {
    const { c, deps } = setup();
    c.next();
    expect(c.state.index).toBe(1);
    return { c, deps };
  }

  it("moves on a beat after the last allowed pick, not before", async () => {
    vi.useFakeTimers();
    try {
      const { c } = await onNotes();
      c.toggle("notes", "fruit");
      c.toggle("notes", "woods");
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 2);
      expect(c.state.index).toBe(1);
      c.toggle("notes", "floral");
      await vi.advanceTimersByTimeAsync(ADVANCE_MS - 1);
      expect(c.state.index).toBe(1);
      await vi.advanceTimersByTimeAsync(1);
      expect(c.state.index).toBe(2);
      expect(c.state.direction).toBe(1);
      c.dispose();
    } finally {
      vi.useRealTimers();
    }
  });

  it("moves on after a single-choice pick and after Not sure", async () => {
    vi.useFakeTimers();
    try {
      const { c } = await onNotes();
      c.toggle("notes", "unsure");
      await vi.advanceTimersByTimeAsync(ADVANCE_MS);
      expect(c.state.index).toBe(2);
      c.toggle("moods", "calm");
      c.toggle("impressions", "bold");
      c.toggle("occasions", "everyday");
      c.next();
      c.next();
      c.next();
      expect(c.state.index).toBe(5);
      c.toggle("projection", "close");
      await vi.advanceTimersByTimeAsync(ADVANCE_MS);
      expect(c.state.index).toBe(6);
      c.dispose();
    } finally {
      vi.useRealTimers();
    }
  });

  it("stays put when a pick is taken back, or the shopper goes back, moves or exits first", async () => {
    vi.useFakeTimers();
    try {
      const { c } = await onNotes();
      for (const id of ["fruit", "woods", "floral"]) c.toggle("notes", id);
      c.toggle("notes", "floral");
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 2);
      expect(c.state.index).toBe(1);
      c.toggle("notes", "floral");
      c.back();
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 2);
      expect(c.state.index).toBe(0);
      c.next();
      c.next();
      c.toggle("moods", "calm");
      c.toggle("moods", "unsure");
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
      const { c } = await onNotes();
      for (const id of ["fruit", "woods", "floral"]) c.toggle("notes", id);
      await vi.advanceTimersByTimeAsync(ADVANCE_MS);
      expect(c.state.index).toBe(2);
      c.back();
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 3);
      expect(c.state.index).toBe(1);
      c.dispose();
    } finally {
      vi.useRealTimers();
    }
  });

  it("never finishes the quiz by itself from the last question", async () => {
    vi.useFakeTimers();
    try {
      const { c, deps } = setup();
      c.toggle("notes", "fruit");
      c.toggle("moods", "calm");
      c.toggle("impressions", "bold");
      c.toggle("occasions", "everyday");
      c.toggle("projection", "close");
      for (let i = 0; i < 6; i++) c.next();
      expect(c.state.index).toBe(6);
      c.toggle("avoids", "no-fragrance");
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 3);
      expect(c.state.phase).toBe("question");
      expect(deps.preview).not.toHaveBeenCalled();
      c.dispose();
    } finally {
      vi.useRealTimers();
    }
  });

  it("a disposed quiz does not move on", async () => {
    vi.useFakeTimers();
    try {
      const { c } = await onNotes();
      c.toggle("notes", "unsure");
      c.dispose();
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 2);
      expect(c.state.index).toBe(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("moves on a beat after the third favourite, and not if one is removed first", async () => {
    vi.useFakeTimers();
    try {
      const { c } = setup();
      c.selectFavorite(perfume);
      c.selectFavorite({ ...perfume, id: "example-edp", concentration: "Eau de parfum" });
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 2);
      expect(c.state.index).toBe(0);
      c.selectFavorite({ ...perfume, id: "example-parfum", concentration: "Parfum" });
      await vi.advanceTimersByTimeAsync(ADVANCE_MS - 1);
      expect(c.state.index).toBe(0);
      await vi.advanceTimersByTimeAsync(1);
      expect(c.state.index).toBe(1);
      c.back();
      c.removeFavorite(2);
      c.selectFavorite({ ...perfume, id: "example-extrait", concentration: "Extrait" });
      c.removeFavorite(2);
      await vi.advanceTimersByTimeAsync(ADVANCE_MS * 2);
      expect(c.state.index).toBe(0);
      expect(c.state.answers.favourites).toHaveLength(2);
      c.dispose();
    } finally {
      vi.useRealTimers();
    }
  });

  it("a custom name that fills the three also moves on", async () => {
    vi.useFakeTimers();
    try {
      const { c } = setup();
      c.selectFavorite(perfume);
      c.selectFavorite({ ...perfume, id: "example-edp", concentration: "Eau de parfum" });
      c.search("Unknown perfume");
      c.addCustomFavorite();
      await vi.advanceTimersByTimeAsync(ADVANCE_MS);
      expect(c.state.answers.favourites).toHaveLength(3);
      expect(c.state.index).toBe(1);
      c.dispose();
    } finally {
      vi.useRealTimers();
    }
  });
});
