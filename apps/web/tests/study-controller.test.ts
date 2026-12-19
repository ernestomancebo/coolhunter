import { describe, expect, it, vi } from "vitest";
import { ProblemError, type StudyState } from "@/lib/profile";
import { isSelfiePathname } from "@/lib/selfie";
import type { Uploader } from "@/lib/selfie-attachments";
import { StudyController, type StudyApi } from "@/lib/study-controller";
import type { StudyUi } from "@/lib/study-flow";

const USER = "user_2abcDEF";
const ID = "11111111-1111-4111-8111-111111111111";
const photo = (type = "image/jpeg", size = 1024) =>
  new File([new Uint8Array(size)], "me.jpg", { type });

const study = (over: Partial<StudyState> = {}): StudyState => ({
  step: "q_jewellery",
  season: null,
  palette: [],
  neutrals: [],
  white_reference: true,
  confirmed: false,
  ...over,
});

function setup(api: Partial<StudyApi> = {}, userId: string | null = USER) {
  const upload = vi.fn<Uploader>(async (pathname, _b, o) => ({
    pathname,
    url: "",
    downloadUrl: "",
    contentType: o.contentType,
    contentDisposition: "",
    etag: "e",
  }));
  const full: StudyApi = {
    sendSelfie: vi.fn(async () => study()),
    sendAnswers: vi.fn(async () =>
      study({ step: "playback", season: "Soft Autumn", palette: ["olive"], neutrals: ["cream"] }),
    ),
    confirmStudy: vi.fn(async () => study({ step: "confirmed", confirmed: true })),
    discardStudy: vi.fn(async () => {}),
    ...api,
  };
  const controller = new StudyController({
    userId: () => userId,
    upload,
    api: full,
    newId: () => ID,
  });
  const seen: StudyUi[] = [];
  controller.subscribe((s) => seen.push(s));
  return { controller, upload, api: full, seen };
}

describe("StudyController", () => {
  it("uploads to selfies/{userId}/{uuid}, sends only the pathname, and lands on the questions", async () => {
    const { controller, upload, api, seen } = setup();
    await controller.chooseFile(photo());
    const pathname = upload.mock.calls[0]![0];
    expect(pathname).toBe(`selfies/${USER}/${ID}`);
    expect(isSelfiePathname(pathname, USER)).toBe(true);
    expect(api.sendSelfie).toHaveBeenCalledWith(pathname);
    expect(seen.map((s) => s.kind)).toEqual(["uploading", "measuring", "questions"]);
  });

  it("stops a bad file in the browser without uploading", async () => {
    const { controller, upload } = setup();
    await controller.chooseFile(photo("application/pdf"));
    expect(controller.state).toEqual({ kind: "error", slug: "invalid-photo" });
    await controller.chooseFile(photo("image/jpeg", 11 * 1024 * 1024));
    expect(controller.state).toEqual({ kind: "error", slug: "photo-too-large" });
    expect(upload).not.toHaveBeenCalled();
  });

  it("maps the API's selfie problems to error states", async () => {
    for (const slug of ["too-dark", "no-face-found", "invalid-photo", "photo-too-large"]) {
      const { controller } = setup({
        sendSelfie: async () => {
          throw new ProblemError(slug, 422);
        },
      });
      await controller.chooseFile(photo());
      expect(controller.state).toEqual({ kind: "error", slug });
    }
  });

  it("offers Retake and Use this read when no white reference was seen", async () => {
    const { controller } = setup({ sendSelfie: async () => study({ white_reference: false }) });
    await controller.chooseFile(photo());
    expect(controller.state.kind).toBe("no_reference");
    controller.useThisRead();
    expect(controller.state.kind).toBe("questions");
  });

  it("shows a generic error for an unknown failure and for a failed upload", async () => {
    const a = setup({
      sendSelfie: async () => {
        throw new Error("boom");
      },
    });
    await a.controller.chooseFile(photo());
    expect(a.controller.state).toEqual({ kind: "error", slug: "generic" });
    const b = setup();
    b.upload.mockRejectedValueOnce(new Error("offline"));
    await b.controller.chooseFile(photo());
    expect(b.controller.state).toEqual({ kind: "error", slug: "generic" });
    const c = setup({}, null);
    await c.controller.chooseFile(photo());
    expect(c.controller.state.kind).toBe("error");
    expect(c.upload).not.toHaveBeenCalled();
  });

  it("answers, shows the result, and confirms", async () => {
    const { controller, api } = setup();
    await controller.chooseFile(photo());
    await controller.answer("gold", "tans");
    expect(api.sendAnswers).toHaveBeenCalledWith("gold", "tans");
    expect(controller.state).toEqual({
      kind: "result",
      season: "Soft Autumn",
      palette: ["olive"],
      neutrals: ["cream"],
    });
    await controller.confirm();
    expect(controller.state.kind).toBe("confirmed");
  });

  it("goes to timed_out on a study-not-ready at the answers or at confirm", async () => {
    const gone = async () => {
      throw new ProblemError("study-not-ready", 409);
    };
    const a = setup({ sendAnswers: gone });
    await a.controller.chooseFile(photo());
    await a.controller.answer("gold", "tans");
    expect(a.controller.state.kind).toBe("timed_out");
    const b = setup({ confirmStudy: gone });
    await b.controller.chooseFile(photo());
    await b.controller.answer("gold", "tans");
    await b.controller.confirm();
    expect(b.controller.state.kind).toBe("timed_out");
  });

  it("never keeps the readout: no state carries the white reference or the pathname", async () => {
    const { controller, seen } = setup({
      sendSelfie: async () => study({ white_reference: false }),
    });
    await controller.chooseFile(photo());
    const text = JSON.stringify(seen);
    expect(text).not.toContain("white_reference");
    expect(text).not.toContain("selfies/");
  });

  it("discard clears the server study and returns to idle", async () => {
    const { controller, api } = setup();
    await controller.chooseFile(photo());
    await controller.discard();
    expect(api.discardStudy).toHaveBeenCalled();
    expect(controller.state.kind).toBe("idle");
  });

  describe("races", () => {
    const deferred = <T>() => {
      let resolve!: (v: T) => void;
      let reject!: (e: unknown) => void;
      const promise = new Promise<T>((res, rej) => ((resolve = res), (reject = rej)));
      return { promise, resolve, reject };
    };

    it("ignores a second confirm: one request, and the state stays confirmed", async () => {
      const first = deferred<StudyState>();
      const confirmStudy = vi
        .fn<StudyApi["confirmStudy"]>()
        .mockReturnValueOnce(first.promise)
        .mockRejectedValue(new ProblemError("study-not-ready", 409));
      const { controller } = setup({ confirmStudy });
      await controller.chooseFile(photo());
      await controller.answer("gold", "tans");
      const one = controller.confirm();
      const two = controller.confirm();
      first.resolve(study({ step: "confirmed", confirmed: true }));
      await Promise.all([one, two]);
      await controller.confirm();
      expect(confirmStudy).toHaveBeenCalledTimes(1);
      expect(controller.state.kind).toBe("confirmed");
    });

    it("ignores a second choose while uploading: one upload", async () => {
      const gate = deferred<StudyState>();
      const { controller, upload } = setup({ sendSelfie: () => gate.promise });
      const one = controller.chooseFile(photo());
      await controller.chooseFile(photo());
      gate.resolve(study());
      await one;
      expect(upload).toHaveBeenCalledTimes(1);
      expect(controller.state.kind).toBe("questions");
    });

    it("drops a failure that arrives after retake", async () => {
      const gate = deferred<StudyState>();
      const { controller } = setup({ sendSelfie: () => gate.promise });
      const pending = controller.chooseFile(photo());
      await Promise.resolve();
      controller.retake();
      gate.promise.catch(() => {}); // the controller may not be awaiting it yet; the rejection is the point
      gate.reject(new ProblemError("too-dark", 422));
      await pending;
      expect(controller.state.kind).toBe("idle");
    });

    it("drops a success that arrives after discard, keeping no result", async () => {
      const gate = deferred<StudyState>();
      const { controller, seen } = setup({ sendSelfie: () => gate.promise });
      const pending = controller.chooseFile(photo());
      await Promise.resolve();
      await controller.discard();
      gate.resolve(study());
      await pending;
      expect(controller.state.kind).toBe("idle");
      expect(seen.map((s) => s.kind)).not.toContain("questions");
    });

    it("treats answer, confirm and useThisRead from the wrong screen as no-ops", async () => {
      const { controller, api } = setup();
      await controller.answer("gold", "tans");
      await controller.confirm();
      controller.useThisRead();
      expect(api.sendAnswers).not.toHaveBeenCalled();
      expect(api.confirmStudy).not.toHaveBeenCalled();
      expect(controller.state.kind).toBe("idle");
    });
  });
});
