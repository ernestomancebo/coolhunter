import type { FragranceQuestion } from "@/lib/fragrance-quiz";
import type { FragranceQuizController, FragranceState } from "@/lib/fragrance-quiz-controller";
import { ScentIcon } from "./fragrance-icons";

export function FragranceOptions({
  question,
  controller,
  state,
}: {
  question: FragranceQuestion;
  controller: FragranceQuizController;
  state: FragranceState;
}) {
  const picks = controller.picks(question.id);
  const options = question.unsure
    ? [...question.options, { id: "unsure", label: "Not sure yet", description: "" }]
    : question.options;
  return (
    <div className="w-full space-y-4">
      <p
        role="status"
        className="text-center text-sm font-medium text-neutral-600 dark:text-neutral-300"
      >
        {picks.includes("unsure")
          ? "Not sure selected"
          : picks.includes("no-fragrance")
            ? "Fragrance-free selected"
            : `${picks.length} of ${question.max_choices} selected`}
      </p>
      <div
        className={`grid gap-3 ${question.id === "projection" || question.id === "occasions" ? "grid-cols-1 sm:grid-cols-2" : "grid-cols-2 sm:grid-cols-3"}`}
      >
        {options.map((option) => {
          const selected = picks.includes(option.id);
          const special = option.id === "unsure" || option.id === "no-fragrance";
          const locked = question.id === "avoids" && state.answers.notes.includes(option.id);
          const capped =
            !selected &&
            !special &&
            question.max_choices !== 1 &&
            !picks.some((p) => p === "unsure" || p === "no-fragrance") &&
            picks.length >= question.max_choices;
          return (
            <button
              key={option.id}
              type="button"
              aria-pressed={selected}
              disabled={state.busy || locked || capped}
              onClick={() => controller.toggle(question.id, option.id)}
              className={`flex min-h-24 flex-col items-center justify-center gap-2 rounded-2xl border p-3 text-center transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-40 ${selected ? "border-neutral-900 bg-neutral-100 dark:border-neutral-100 dark:bg-neutral-800" : "border-neutral-300 hover:border-neutral-500 dark:border-neutral-700"} ${special ? "col-span-full min-h-12 flex-row" : ""}`}
            >
              {question.id === "projection" && !special ? (
                <span aria-hidden="true" className="relative grid size-10 place-items-center">
                  {Array.from(
                    { length: option.id === "close" ? 1 : option.id === "moderate" ? 2 : 3 },
                    (_, i) => (
                      <span
                        key={i}
                        className="absolute rounded-full border border-current"
                        style={{ width: 12 + i * 12, height: 12 + i * 12 }}
                      />
                    ),
                  )}
                </span>
              ) : (
                <ScentIcon id={option.id} className={special ? "size-5" : "size-9"} />
              )}
              <span className="font-medium">{option.label}</span>
              {option.description && (
                <span className="text-xs text-neutral-600 dark:text-neutral-400">
                  {option.description}
                </span>
              )}
              {locked && <span className="text-xs">Already liked</span>}
            </button>
          );
        })}
      </div>
    </div>
  );
}
