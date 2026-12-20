/**
 * The style quiz as a state machine: the question shown, the picks, the preview of the result and the
 * one save. React-free; a screen subscribes and reads `state`.
 *
 * A preview or save in flight sets `busy`, which also refuses a second one. After `dispose`, anything
 * that settles late changes nothing. Filling a question's last allowed pick moves on after a short
 * beat (not from the last question, which the shopper finishes themselves); any other action cancels it.
 */
import { SAVE_FAILED } from "./profile-edits";
import type { QuizAnswers, QuizDefinition, QuizQuestion, StyleResult } from "./style-quiz";

const AVOID = "avoid";
export const SAVED_NOTICE = "Style saved";
/** How long the screen shows a question's last allowed pick before moving on (onboarding's beat). */
export const ADVANCE_MS = 400;
export const PREVIEW_FAILED = "We couldn't score your answers. Try again.";

export type QuizPhase = "question" | "result" | "saved" | "exited";

export type QuizState = {
  phase: QuizPhase;
  index: number;
  direction: 1 | -1;
  answers: QuizAnswers;
  result: StyleResult | null;
  busy: boolean;
  error: string | null;
  notice: string | null;
};

export type QuizDeps = {
  preview(answers: QuizAnswers): Promise<StyleResult>;
  confirm(answers: QuizAnswers): Promise<unknown>;
};

type Listener = () => void;

export class StyleQuizController {
  state: QuizState = {
    phase: "question",
    index: 0,
    direction: 1,
    answers: {},
    result: null,
    busy: false,
    error: null,
    notice: null,
  };
  private readonly listeners = new Set<Listener>();
  private disposed = false;
  private beat: ReturnType<typeof setTimeout> | null = null;

  constructor(
    private readonly definition: QuizDefinition,
    private readonly deps: QuizDeps,
  ) {}

  subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  dispose = (): void => {
    this.clearBeat();
    this.disposed = true;
  };

  private clearBeat(): void {
    if (this.beat !== null) clearTimeout(this.beat);
    this.beat = null;
  }

  private set(patch: Partial<QuizState>): void {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((listener) => listener());
  }

  private get question(): QuizQuestion {
    return this.definition.questions[this.state.index]!;
  }

  private get live(): boolean {
    return !this.disposed && this.state.phase !== "exited" && this.state.phase !== "saved";
  }

  private likedElsewhere(optionId: string): boolean {
    return Object.entries(this.state.answers).some(
      ([id, picks]) => id !== AVOID && picks.includes(optionId),
    );
  }

  count = (questionId: string): number => this.state.answers[questionId]?.length ?? 0;

  toggle = (questionId: string, optionId: string): void => {
    if (!this.live || this.state.busy || this.state.phase !== "question") return;
    this.clearBeat();
    const question = this.definition.questions.find((q) => q.id === questionId);
    if (!question) return;
    const picks = this.state.answers[questionId] ?? [];
    let next: string[];
    if (picks.includes(optionId)) next = picks.filter((id) => id !== optionId);
    else if (picks.length >= question.max_choices) return;
    else if (questionId === AVOID && this.likedElsewhere(optionId)) return;
    else next = [...picks, optionId];
    const answers = { ...this.state.answers, [questionId]: next };
    // An option is liked or avoided, never both: liking one drops it from the avoided picks.
    if (questionId !== AVOID && next.includes(optionId) && !picks.includes(optionId)) {
      const avoided = answers[AVOID];
      if (avoided?.includes(optionId)) answers[AVOID] = avoided.filter((id) => id !== optionId);
    }
    this.set({ answers, error: null });
    const added = next.length > picks.length;
    const last = this.state.index === this.definition.questions.length - 1;
    if (added && next.length === question.max_choices && !last) {
      const index = this.state.index;
      this.beat = setTimeout(() => {
        this.beat = null;
        if (this.state.index === index && this.count(questionId) === question.max_choices) {
          this.next();
        }
      }, ADVANCE_MS);
    }
  };

  canNext = (): boolean => {
    const q = this.question;
    return !q.required || this.count(q.id) >= 1;
  };

  nextLabel = (): "Next" | "Skip" | "Finish" => {
    const q = this.question;
    const picks = this.count(q.id);
    if (this.state.index === this.definition.questions.length - 1 && picks > 0) return "Finish";
    if (!q.required && picks === 0) return "Skip";
    return "Next";
  };

  next = (): void => {
    this.clearBeat();
    if (!this.live || this.state.busy || this.state.phase !== "question" || !this.canNext()) return;
    if (this.state.index < this.definition.questions.length - 1) {
      this.set({ index: this.state.index + 1, direction: 1, error: null });
      return;
    }
    void this.preview();
  };

  private async preview(): Promise<void> {
    this.set({ busy: true, error: null });
    try {
      const result = await this.deps.preview(this.state.answers);
      if (!this.live) return;
      this.set({ busy: false, phase: "result", result, direction: 1 });
    } catch {
      if (this.live) this.set({ busy: false, error: PREVIEW_FAILED });
    }
  }

  back = (): void => {
    this.clearBeat();
    if (!this.live || this.state.busy || this.state.phase !== "question" || this.state.index === 0)
      return;
    this.set({ index: this.state.index - 1, direction: -1, error: null });
  };

  /** From the result, back to question 1 with every pick kept. */
  review = (): void => {
    this.clearBeat();
    if (!this.live || this.state.busy || this.state.phase !== "result") return;
    this.set({ phase: "question", index: 0, direction: -1, error: null });
  };

  exit = (): void => {
    this.clearBeat();
    if (this.disposed) return;
    this.set({ phase: "exited", error: null });
  };

  confirm = (): void => {
    if (!this.live || this.state.busy || this.state.phase !== "result") return;
    void this.save();
  };

  private async save(): Promise<void> {
    this.set({ busy: true, error: null });
    try {
      await this.deps.confirm(this.state.answers);
      if (!this.live) return;
      this.set({ busy: false, phase: "saved", notice: SAVED_NOTICE });
    } catch {
      if (this.live) this.set({ busy: false, error: SAVE_FAILED });
    }
  }
}
