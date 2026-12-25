import { describe, expect, it } from "vitest";
import { progressFor } from "@/lib/profile-progress";
import { chatEmptyProps, starterPrompts } from "@/lib/starter-prompts";
import { profile } from "./profile-fixture";

const ALWAYS = ["Help me find a perfume I'd love.", "What can you help me with?"];

describe("chatEmptyProps", () => {
  it("gives a failed profile read no progress and the two always-prompts", () => {
    expect(chatEmptyProps(null)).toEqual({ progress: null, prompts: ALWAYS });
  });

  it("gives a profile its progress and starter prompts", () => {
    const view = profile({
      colour: { season: "Soft Autumn", palette: ["olive"], neutrals: ["cream"] },
    });
    expect(chatEmptyProps(view)).toEqual({
      progress: progressFor(view),
      prompts: ["Which colours suit me best?", ...ALWAYS],
    });
    expect(chatEmptyProps(view).prompts).toEqual(starterPrompts(view));
  });
});
