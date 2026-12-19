"use client";

import type { ReactNode } from "react";
import { GenderCards } from "@/components/profile/gender-cards";
import { CountryCurrency } from "@/components/profile/country-currency";
import { SizeCards } from "@/components/profile/size-cards";
import type { FlowActions, FlowState } from "@/lib/onboarding-controller";
import type { OnboardingStep } from "@/lib/profile";

export const HEADINGS: Record<OnboardingStep, string> = {
  gender: "Which describes you best?",
  sizes: "Gear up",
  colour: "Find your colours",
  shopping: "Where are you shopping from?",
};

/** The body of one step; the colour step's three screens come in as `colour`. */
export function StepBody({
  state,
  actions,
  colour,
}: {
  state: FlowState;
  actions: FlowActions;
  colour: ReactNode;
}) {
  const { profile } = state;
  switch (state.step) {
    case "gender":
      return <GenderCards value={profile.gender} onChange={actions.pickGender} />;
    case "sizes":
      return <SizeCards gender={profile.gender} value={state.sizes} onChange={actions.setSizes} />;
    case "colour":
      return <>{colour}</>;
    case "shopping":
      return (
        <CountryCurrency
          country={profile.country}
          currency={profile.currency}
          onChange={actions.setLocation}
        />
      );
  }
}
