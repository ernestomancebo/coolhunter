import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { ForgetDialog } from "@/components/profile/forget-dialog";
import { canForget, ForgetAction, FORGET_FAILED } from "@/lib/forget";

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

describe("canForget", () => {
  it("accepts the phrase exactly, in any case, with spaces around", () => {
    expect(canForget("forget me")).toBe(true);
    expect(canForget("Forget Me")).toBe(true);
    expect(canForget("FORGET ME")).toBe(true);
    expect(canForget("  forget me  ")).toBe(true);
  });
  it("rejects anything else", () => {
    expect(canForget("forget")).toBe(false);
    expect(canForget("forget me please")).toBe(false);
    expect(canForget("forget  me")).toBe(false);
    expect(canForget("forgetme")).toBe(false);
    expect(canForget("")).toBe(false);
    expect(canForget("   ")).toBe(false);
  });
});

describe("ForgetAction", () => {
  it("sends one DELETE for a double submit, then tells the page once", async () => {
    const gate = deferred();
    const del = vi.fn(() => gate.promise);
    const onDone = vi.fn();
    const action = new ForgetAction(del, onDone);
    void action.submit("forget me");
    void action.submit("forget me");
    expect(action.phase).toBe("deleting");
    gate.resolve();
    await tick();
    void action.submit("forget me");
    expect(del).toHaveBeenCalledTimes(1);
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(action.phase).toBe("done");
  });

  it("sends nothing unless the phrase matches (Enter in the input included)", async () => {
    const del = vi.fn(async () => {});
    const action = new ForgetAction(del, () => {});
    await action.submit("forget");
    await action.submit("");
    expect(del).not.toHaveBeenCalled();
    expect(action.phase).toBe("idle");
  });

  it("stays open with an inline error on failure and allows another try", async () => {
    const del = vi.fn().mockRejectedValueOnce(new Error("down")).mockResolvedValueOnce(undefined);
    const onDone = vi.fn();
    const action = new ForgetAction(del, onDone);
    await action.submit("forget me");
    expect(action.phase).toBe("idle");
    expect(action.error).toBe(FORGET_FAILED);
    expect(onDone).not.toHaveBeenCalled();
    const retry = action.submit("forget me");
    expect(action.error).toBeNull();
    await retry;
    expect(onDone).toHaveBeenCalledTimes(1);
  });

  it("cannot be closed while the delete is in flight", async () => {
    const gate = deferred();
    const action = new ForgetAction(
      () => gate.promise,
      () => {},
    );
    expect(action.canClose()).toBe(true);
    void action.submit("forget me");
    expect(action.canClose()).toBe(false);
    gate.resolve();
    await tick();
    expect(action.canClose()).toBe(false);
  });
});

describe("forget dialog markup", () => {
  const html = renderToStaticMarkup(
    createElement(ForgetDialog, { onForget: () => {}, onClose: () => {} }),
  );

  it("is a labelled modal dialog", () => {
    expect(html).toMatch(/role="dialog"/);
    expect(html).toMatch(/aria-modal="true"/);
    const labelledBy = /aria-labelledby="([^"]+)"/.exec(html)![1]!;
    expect(html).toMatch(
      new RegExp(`<h2[^>]*id="${labelledBy.replace(/:/g, "\\:")}"[^>]*>Forget my profile<`),
    );
  });

  it("lists what is deleted, says it cannot be undone and asks for the phrase", () => {
    expect(html).toContain("conversations");
    expect(html).toContain("sizes");
    expect(html).toContain("cannot be undone");
    expect(html).toContain("forget me");
  });

  it("names the closet", () => {
    expect(html).toContain(
      "Your closet, if you use it: every garment, its pictures and any photo still waiting",
    );
  });

  it("starts with the destructive button disabled", () => {
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Forget my profile</);
  });
});
