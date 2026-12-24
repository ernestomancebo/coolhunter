import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

const render = (props: Partial<Parameters<typeof ConfirmDialog>[0]> = {}) =>
  renderToStaticMarkup(
    createElement(
      ConfirmDialog,
      {
        title: "Exit the quiz?",
        confirmLabel: "Exit quiz",
        onConfirm() {},
        onCancel() {},
        ...props,
      },
      "Your answers will be discarded.",
    ),
  );

describe("ConfirmDialog", () => {
  it("names the action, what is lost and both choices", () => {
    const html = render({ detail: "You are on question 5 of 8." });
    expect(html).toContain("Exit the quiz?");
    expect(html).toContain("You are on question 5 of 8.");
    expect(html).toContain("Your answers will be discarded.");
    expect(html).toContain("Keep going");
    expect(html).toContain("Exit quiz");
  });

  it("puts the safe choice first so it takes focus", () => {
    const html = render();
    expect(html.indexOf("Keep going")).toBeLessThan(html.indexOf("Exit quiz"));
  });

  it("shows a decorative sign in the tone of the loss", () => {
    expect(render({ tone: "warning" })).toContain("bg-warning-soft");
    expect(render({ tone: "danger" })).toContain("bg-danger-soft");
    expect(render()).toContain('aria-hidden="true"');
  });

  it("is a labelled modal dialog", () => {
    const html = render();
    expect(html).toContain('role="dialog"');
    expect(html).toContain("aria-labelledby");
  });
});
