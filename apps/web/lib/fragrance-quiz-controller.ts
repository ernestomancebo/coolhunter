import type {
  Favorite,
  FragranceAnswers,
  FragranceDefinition,
  FragrancePreview,
  FragranceProfile,
  FragranceQuestionId,
} from "./fragrance-quiz";
import { normalizeFragranceName } from "./fragrance-quiz";
import { SAVE_FAILED } from "./profile-edits";

/** Wait this long after the last keystroke before searching. */
export const SEARCH_DEBOUNCE_MS = 600;
/** At most this many searches reach the API in one window; the next waits for the window to end. */
export const SEARCH_LIMIT = 8;
export const SEARCH_WINDOW_MS = 60_000;

/** How long the screen shows a question's last pick before moving on (the style quiz's and onboarding's beat). */
export const ADVANCE_MS = 400;

const DUPLICATE_FAVORITE = "That fragrance is already in your list.";

export type FragranceState = {
  phase: "question" | "result" | "saved" | "exited";
  index: number;
  direction: 1 | -1;
  answers: FragranceAnswers;
  result: FragrancePreview | null;
  busy: boolean;
  error: string | null;
  query: string;
  searchResults: FragranceProfile[];
  searching: boolean;
  searchError: string | null;
  searched: boolean;
};
export type FragranceDeps = {
  searchFavorites(query: string): Promise<FragranceProfile[]>;
  preview(answers: FragranceAnswers): Promise<FragrancePreview>;
  confirm(answers: FragranceAnswers): Promise<unknown>;
};
const exclusive = (id: string) => id === "unsure" || id === "no-fragrance";

export class FragranceQuizController {
  state: FragranceState;
  private disposed = false;
  private searchToken = 0;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private beat: ReturnType<typeof setTimeout> | null = null;
  private windowStart: number | null = null;
  private sent = 0;
  private listeners = new Set<() => void>();
  constructor(
    private readonly definition: FragranceDefinition,
    private readonly deps: FragranceDeps,
  ) {
    this.state = {
      phase: "question",
      index: 0,
      direction: 1,
      answers: {
        version: definition.version,
        favourites: [],
        notes: [],
        moods: [],
        impressions: [],
        occasions: [],
        projection: "",
        avoids: [],
      },
      result: null,
      busy: false,
      error: null,
      query: "",
      searchResults: [],
      searching: false,
      searchError: null,
      searched: false,
    };
  }
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  private set(patch: Partial<FragranceState>) {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((listener) => listener());
  }
  private get live() {
    return !this.disposed && this.state.phase !== "saved" && this.state.phase !== "exited";
  }
  private get editing() {
    return this.live && !this.state.busy && this.state.phase === "question";
  }
  private get question() {
    return this.definition.questions[this.state.index]!;
  }
  private cancelSearch() {
    this.searchToken++;
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
  }
  private clearBeat() {
    if (this.beat !== null) clearTimeout(this.beat);
    this.beat = null;
  }
  dispose = () => {
    this.cancelSearch();
    this.clearBeat();
    this.disposed = true;
  };
  picks = (q: FragranceQuestionId): string[] => {
    if (q === "favourites") return [];
    if (q === "projection")
      return this.state.answers.projection ? [this.state.answers.projection] : [];
    return this.state.answers[q];
  };
  count = (q: FragranceQuestionId) =>
    q === "favourites" ? this.state.answers.favourites.length : this.picks(q).length;
  toggle = (q: FragranceQuestionId, id: string) => {
    if (!this.editing || q === "favourites") return;
    this.clearBeat();
    const question = this.definition.questions.find((question) => question.id === q);
    if (
      !question ||
      (!question.options.some((o) => o.id === id) && !(question.unsure && id === "unsure"))
    )
      return;
    if (q === "avoids" && this.state.answers.notes.includes(id)) return;
    const picks = this.picks(q);
    let next: string[];
    if (picks.includes(id)) next = picks.filter((p) => p !== id);
    else if (exclusive(id) || question.max_choices === 1) next = [id];
    else {
      const normal = picks.filter((p) => !exclusive(p));
      if (normal.length >= question.max_choices) return;
      next = [...normal, id];
    }
    const answers = { ...this.state.answers, [q]: q === "projection" ? (next[0] ?? "") : next };
    if (q === "notes" && next.includes(id)) answers.avoids = answers.avoids.filter((p) => p !== id);
    this.set({ answers, error: null });
    // The question is complete when the limit is reached, one choice is all it takes, or the
    // shopper picked "Not sure" or "Fragrance-free". Move on after a beat; never from the last
    // question, which the shopper finishes themselves.
    const added = !picks.includes(id);
    const full = exclusive(id) || question.max_choices === 1 || next.length >= question.max_choices;
    if (added && full && this.state.index < this.definition.questions.length - 1) {
      const index = this.state.index;
      this.beat = setTimeout(() => {
        this.beat = null;
        if (this.state.index === index && this.picks(q).includes(id)) this.next();
      }, ADVANCE_MS);
    }
  };
  search = (query: string) => {
    if (!this.editing) return;
    this.cancelSearch();
    const trimmed = query.trim();
    const valid = trimmed.length >= 2 && trimmed.length <= 120;
    this.set({
      query,
      searchResults: [],
      searching: valid,
      searchError: null,
      searched: false,
      error: null,
    });
    if (!valid) return;
    const token = this.searchToken;
    this.timer = setTimeout(() => {
      this.timer = null;
      this.dispatch(trimmed, token);
    }, SEARCH_DEBOUNCE_MS);
  };
  /** Sends the search, or holds it until the minute is up once SEARCH_LIMIT have gone out; the next window then starts fresh. */
  private dispatch(query: string, token: number) {
    if (!this.live || token !== this.searchToken) return;
    const now = Date.now();
    if (this.windowStart === null || now - this.windowStart >= SEARCH_WINDOW_MS) {
      this.windowStart = now;
      this.sent = 0;
    }
    if (this.sent >= SEARCH_LIMIT) {
      this.timer = setTimeout(
        () => {
          this.timer = null;
          this.dispatch(query, token);
        },
        this.windowStart + SEARCH_WINDOW_MS - now,
      );
      return;
    }
    this.sent++;
    void this.lookup(query, token);
  }
  private async lookup(query: string, token: number) {
    try {
      const searchResults = await this.deps.searchFavorites(query);
      if (this.live && token === this.searchToken)
        this.set({ searchResults, searching: false, searched: true });
    } catch {
      if (this.live && token === this.searchToken)
        this.set({
          searching: false,
          searched: true,
          searchError: "We couldn't search fragrances. Try again or add the name.",
        });
    }
  }
  retrySearch = () => this.search(this.state.query);
  private addFavorite(favorite: Favorite): boolean {
    if (!this.editing) return false;
    const favourites = this.state.answers.favourites;
    if (favourites.length >= 3) return false;
    const key = normalizeFragranceName(favorite.label);
    const duplicate = favourites.some((f) =>
      favorite.provider_id
        ? f.provider_id === favorite.provider_id
        : !f.provider_id && normalizeFragranceName(f.label) === key,
    );
    if (duplicate) {
      this.set({ error: DUPLICATE_FAVORITE });
      return false;
    }
    this.set({
      answers: { ...this.state.answers, favourites: [...favourites, favorite] },
      error: null,
    });
    // Three favourites is the limit: move on after a beat, unless one is taken back first.
    if (favourites.length + 1 >= 3) {
      this.clearBeat();
      const index = this.state.index;
      this.beat = setTimeout(() => {
        this.beat = null;
        if (this.state.index === index && this.state.answers.favourites.length >= 3) this.next();
      }, ADVANCE_MS);
    }
    return true;
  }
  selectFavorite = (profile: FragranceProfile) =>
    this.addFavorite({
      provider_id: profile.id,
      label: [profile.house, profile.name, profile.concentration]
        .filter(Boolean)
        .join(" · ")
        .slice(0, 120),
    });
  addCustomFavorite = () => {
    const label = this.state.query.trim();
    if (label.length < 2 || label.length > 120) return;
    if (this.addFavorite({ provider_id: null, label })) this.search("");
  };
  removeFavorite = (index: number) => {
    this.clearBeat();
    if (!this.editing) return;
    this.set({
      answers: {
        ...this.state.answers,
        favourites: this.state.answers.favourites.filter((_, i) => i !== index),
      },
    });
  };
  canNext = () => this.count(this.question.id) >= this.question.min_choices;
  nextLabel = () =>
    this.count(this.question.id) === 0 && this.question.min_choices === 0
      ? "Skip"
      : this.state.index === this.definition.questions.length - 1
        ? "Finish"
        : "Next";
  next = () => {
    this.clearBeat();
    if (!this.editing || !this.canNext()) return;
    if (this.state.index < this.definition.questions.length - 1) {
      this.set({ index: this.state.index + 1, direction: 1, error: null });
      return;
    }
    this.cancelSearch();
    void this.preview();
  };
  private async preview() {
    this.set({ busy: true, searching: false, error: null });
    try {
      const result = await this.deps.preview(this.state.answers);
      if (this.live) this.set({ phase: "result", result, busy: false, direction: 1 });
    } catch {
      if (this.live)
        this.set({ busy: false, error: "We couldn't prepare your profile. Try again." });
    }
  }
  back = () => {
    this.clearBeat();
    if (this.editing && this.state.index > 0)
      this.set({ index: this.state.index - 1, direction: -1, error: null });
  };
  review = () => {
    this.clearBeat();
    if (this.live && !this.state.busy && this.state.phase === "result")
      this.set({ phase: "question", index: 0, direction: -1, error: null });
  };
  exit = () => {
    if (this.live && !this.state.busy) {
      this.cancelSearch();
      this.clearBeat();
      this.set({ phase: "exited", error: null });
    }
  };
  confirm = () => {
    if (this.live && !this.state.busy && this.state.phase === "result") void this.save();
  };
  private async save() {
    this.set({ busy: true, error: null });
    try {
      await this.deps.confirm(this.state.answers);
      if (this.live) this.set({ busy: false, phase: "saved" });
    } catch {
      if (this.live) this.set({ busy: false, error: SAVE_FAILED });
    }
  }
}
