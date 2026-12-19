/**
 * The logic behind the colour study screens, free of React so it can be tested alone.
 * It uploads the selfie, asks the API for the next step and keeps only the current screen.
 */
import {
  confirmStudy,
  discardStudy,
  ProblemError,
  sendAnswers,
  sendSelfie,
  type StudyState,
} from "./profile";
import { uploadSelfie, type Uploader } from "./selfie-attachments";
import {
  checkFile,
  isErrorSlug,
  studyReducer,
  type Jewellery,
  type StudyEvent,
  type StudyUi,
  type Tan,
} from "./study-flow";

export type StudyApi = {
  sendSelfie(pathname: string): Promise<StudyState>;
  sendAnswers(jewellery: Jewellery, tan: Tan): Promise<StudyState>;
  confirmStudy(): Promise<StudyState>;
  discardStudy(): Promise<void>;
};

export type StudyDeps = {
  userId: () => string | null | undefined;
  upload: Uploader;
  api?: StudyApi;
  newId?: () => string;
};

const defaultApi: StudyApi = {
  sendSelfie: (pathname) => sendSelfie(pathname),
  sendAnswers: (j, t) => sendAnswers(j, t),
  confirmStudy: () => confirmStudy(),
  discardStudy: () => discardStudy(),
};

type Listener = (state: StudyUi) => void;

export class StudyController {
  state: StudyUi = { kind: "idle" };
  private readonly listeners = new Set<Listener>();
  private readonly api: StudyApi;

  constructor(private readonly deps: StudyDeps) {
    this.api = deps.api ?? defaultApi;
  }

  subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  private dispatch(event: StudyEvent): void {
    const next = studyReducer(this.state, event);
    if (next === this.state) return;
    this.state = next;
    this.listeners.forEach((listener) => listener(next));
  }

  /** Bumped on every start, retake, discard and change of answers; a request settling under an old value is stale. */
  private run = 0;
  private busy = false;

  private begin(): number {
    this.busy = true;
    return ++this.run;
  }

  private invalidate(): void {
    this.run++;
    this.busy = false;
  }

  /** True when the request is still the current one; a stale request changes nothing. */
  private current(token: number): boolean {
    if (token !== this.run) return false;
    this.busy = false;
    return true;
  }

  /** The API's slug when the screens know it, "timed_out" for an expired study, else a generic error. */
  private fail(error: unknown): void {
    if (error instanceof ProblemError) {
      if (error.slug === "study-not-ready") return this.dispatch({ type: "timed_out" });
      if (isErrorSlug(error.slug)) return this.dispatch({ type: "failed", slug: error.slug });
    }
    this.dispatch({ type: "failed", slug: "generic" });
  }

  chooseFile = async (file: File): Promise<void> => {
    if (this.busy || (this.state.kind !== "idle" && this.state.kind !== "error")) return;
    const check = checkFile(file);
    if (check !== "ok") {
      return this.dispatch({
        type: "failed",
        slug: check === "bad-type" ? "invalid-photo" : "photo-too-large",
      });
    }
    const userId = this.deps.userId();
    if (!userId) return this.dispatch({ type: "failed", slug: "generic" });
    const token = this.begin();
    this.dispatch({ type: "picked" });
    try {
      const blob = await uploadSelfie(file, userId, this.deps.upload, this.deps.newId);
      if (token !== this.run) return;
      this.dispatch({ type: "uploaded" });
      const study = await this.api.sendSelfie(blob.pathname);
      if (!this.current(token)) return;
      this.dispatch({ type: "read", whiteReference: study.white_reference });
    } catch (error) {
      if (this.current(token)) this.fail(error);
    }
  };

  useThisRead = (): void => {
    if (this.state.kind === "no_reference") this.dispatch({ type: "use_this_read" });
  };

  answer = async (jewellery: Jewellery, tan: Tan): Promise<void> => {
    if (this.busy || this.state.kind !== "questions") return;
    const token = this.begin();
    try {
      const study = await this.api.sendAnswers(jewellery, tan);
      if (!this.current(token)) return;
      if (study.season === null) throw new Error("No season in the study");
      this.dispatch({
        type: "answered",
        season: study.season,
        palette: study.palette,
        neutrals: study.neutrals,
      });
    } catch (error) {
      if (this.current(token)) this.fail(error);
    }
  };

  confirm = async (): Promise<void> => {
    if (this.busy || this.state.kind !== "result") return;
    const token = this.begin();
    try {
      await this.api.confirmStudy();
      if (!this.current(token)) return;
      this.dispatch({ type: "confirmed" });
    } catch (error) {
      if (this.current(token)) this.fail(error);
    }
  };

  retake = (): void => {
    this.invalidate();
    this.dispatch({ type: "retake" });
  };

  changeAnswers = (): void => {
    this.invalidate();
    this.dispatch({ type: "change_answers" });
  };

  /** Drops the open study on the server (best effort) and goes back to the first screen. */
  discard = async (): Promise<void> => {
    this.invalidate();
    this.dispatch({ type: "retake" });
    try {
      await this.api.discardStudy();
    } catch {
      // nothing to keep either way
    }
  };
}
