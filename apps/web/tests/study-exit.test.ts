import { describe, expect, it, vi } from "vitest";
import { StudyExit } from "@/lib/study-exit";

function deferred<T = void>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("StudyExit", () => {
  it("discards a study that holds something, once", () => {
    const discard = vi.fn(async () => {});
    const exit = new StudyExit(() => discard);
    exit.leave("questions", false);
    exit.leave("questions", false);
    expect(discard).toHaveBeenCalledTimes(1);
  });

  it.each(["questions", "measuring", "error", "no_reference", "timed_out", "result"] as const)(
    "discards from %s",
    (kind) => {
      const discard = vi.fn(async () => {});
      new StudyExit(() => discard).leave(kind, false);
      expect(discard).toHaveBeenCalledTimes(1);
    },
  );

  it("leaves an idle or confirmed study alone", () => {
    const discard = vi.fn(async () => {});
    const exit = new StudyExit(() => discard);
    exit.leave("idle", false);
    exit.leave("confirmed", false);
    expect(discard).not.toHaveBeenCalled();
  });

  it("does not discard while a confirm is in flight", () => {
    const discard = vi.fn(async () => {});
    new StudyExit(() => discard).leave("result", true);
    expect(discard).not.toHaveBeenCalled();
  });

  it("does not wait for the discard and survives its failure", async () => {
    const gate = deferred();
    const discard = vi.fn(() => gate.promise);
    const exit = new StudyExit(() => discard);
    expect(() => exit.leave("questions", false)).not.toThrow();
    gate.reject(new Error("offline"));
    await new Promise((r) => setTimeout(r, 0));
    expect(discard).toHaveBeenCalledTimes(1);
  });

  it("reads the latest discard", () => {
    const first = vi.fn(async () => {});
    const second = vi.fn(async () => {});
    let current = first;
    const exit = new StudyExit(() => current);
    current = second;
    exit.leave("result", false);
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledTimes(1);
  });
});
