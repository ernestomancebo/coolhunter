import { Tile } from "@/components/ui/tile";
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
      <p role="status" className="text-center text-sm font-medium text-muted">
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
            <Tile
              key={option.id}
              label={option.label}
              selected={selected}
              disabled={state.busy || locked || capped}
              onClick={() => controller.toggle(question.id, option.id)}
              className={`min-h-24 p-3 ${special ? "col-span-full min-h-12 flex-row" : ""}`}
              icon={
                <>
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
                    <span className="text-xs opacity-70">{option.description}</span>
                  )}
                </>
              }
              description={
                <>
                  {option.description && (
                    <span className="text-xs opacity-70">{option.description}</span>
                  )}
                  {locked && <span className="text-xs">Already liked</span>}
                </>
              }
            />
          );
        })}
      </div>
    </div>
  );
}
