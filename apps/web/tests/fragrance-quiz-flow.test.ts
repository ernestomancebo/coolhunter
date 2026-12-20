import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { FragranceResult } from "@/components/fragrance-quiz/result-reveal";
import { FragranceOptions } from "@/components/fragrance-quiz/question-step";
import { FavoriteSearch } from "@/components/fragrance-quiz/favorite-search";
import { FragranceQuizController } from "@/lib/fragrance-quiz-controller";
import { definition, result, perfume } from "./fragrance-quiz-fixture";
const noop = () => {};
const controller = new FragranceQuizController(definition, {
  searchFavorites: async () => [],
  preview: async () => result,
  confirm: async () => undefined,
});
it("renders cherry icon alongside visible labels and counts", () => {
  const html = renderToStaticMarkup(
    createElement(FragranceOptions, {
      question: definition.questions[1]!,
      controller,
      state: controller.state,
    }),
  );
  expect(html).toContain('data-scent-icon="cherry"');
  expect(html).toContain(">fruit<");
  expect(html).toContain("0 of 3 selected");
});
it("renders concentrations and 10ML attribution in the favourite picker", () => {
  const html = renderToStaticMarkup(
    createElement(FavoriteSearch, {
      controller,
      state: { ...controller.state, searchResults: [perfume], searched: true },
    }),
  );
  expect(html).toContain("Eau de toilette");
  expect(html).toContain("10ML Fragrance Index");
});
it("renders the perfume bottle, disclosed notes and attribution on real results", () => {
  const html = renderToStaticMarkup(
    createElement(FragranceResult, {
      result,
      definition,
      busy: false,
      onReview: noop,
      onConfirm: noop,
    }),
  );
  expect(html).toContain('data-scent-icon="perfume"');
  expect(html).toContain("cedar");
  expect(html).toContain("10ML Fragrance Index");
  expect(html).toContain("Example");
});
it("omits percentage bars for zero evidence and permits confirmation when unavailable", () => {
  const html = renderToStaticMarkup(
    createElement(FragranceResult, {
      result: {
        ...result,
        preferences: { ...result.preferences, affinities: [{ family: "woody", percent: 0 }] },
        matches: [],
        availability: "unavailable",
      },
      definition,
      busy: false,
      onReview: noop,
      onConfirm: noop,
    }),
  );
  expect(html).not.toContain("0%");
  expect(html).toContain("temporarily unavailable");
  expect(html).toContain(">Confirm and save<");
});

it("explains fragrance-free as a saved preference with no quiz suggestions", () => {
  const html = renderToStaticMarkup(
    createElement(FragranceResult, {
      result: {
        ...result,
        matches: [],
        preferences: {
          ...result.preferences,
          title: "Fragrance-free",
          answers: { ...result.preferences.answers, avoids: ["no-fragrance"] },
        },
      },
      definition,
      busy: false,
      onReview: noop,
      onConfirm: noop,
    }),
  );
  expect(html).toContain("No fragrance suggestions");
  expect(html).toContain("My Profile");
});
