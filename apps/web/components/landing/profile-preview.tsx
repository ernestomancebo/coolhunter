import { AttentionDot } from "@/components/ui/attention-dot";

const ROWS = [
  ["Gender", "Female"],
  ["Sizes", "Top M · Bottom M · Feet EU 39"],
  ["Colour palette", "One selfie, deleted right after"],
  ["My Style", "Classic · Elegant"],
  ["My Fragrance", "Woody · Spicy"],
  ["Country and currency", "Spain · EUR"],
] as const;

/**
 * My Profile, drawn with the app's own tokens and a demo profile (no real
 * account). The colour palette is left open so the amber dot and the "Next"
 * step show, as they do for a real person. It is an illustration, labelled as one.
 */
export function ProfilePreview() {
  return (
    <figure className="m-0">
      <div
        role="img"
        aria-label="My Profile for a demo profile: your profile, 5 of 6, with rows for gender, sizes, colour palette, style, fragrance, and country and currency. The colour palette is still to do."
        className="overflow-hidden rounded-card border border-line bg-bg shadow-2xl"
      >
        <div aria-hidden="true" className="flex">
          <div className="hidden w-40 shrink-0 flex-col gap-1.5 border-r border-line p-3 text-sm sm:flex">
            <span className="rounded-tile px-3 py-2.5 text-muted">Chat</span>
            <span className="flex items-center gap-2 rounded-tile bg-fg px-3 py-2.5 font-semibold text-bg">
              My Profile
              <AttentionDot />
            </span>
          </div>
          <div className="min-w-0 flex-1 p-5">
            <p className="text-xs text-muted">
              What the shopper knows about you. Change anything here, or just tell the shopper in
              the chat.
            </p>
            <p className="mt-3 text-sm font-semibold">Your profile · 5 of 6</p>
            <div className="mt-2 flex gap-1">
              {[true, true, false, true, true, true].map((done, index) => (
                <span
                  key={index}
                  className={`h-1.5 flex-1 rounded-sm ${done ? "bg-signal" : "bg-line"}`}
                />
              ))}
            </div>
            <ul className="mt-4 flex flex-col rounded-tile border border-line text-sm">
              {ROWS.map(([title, summary], index) => (
                <li
                  key={title}
                  className={`flex justify-between gap-3 px-3.5 py-3 ${index < ROWS.length - 1 ? "border-b border-line" : ""}`}
                >
                  <span className="flex items-center gap-2 font-semibold">
                    {title}
                    {title === "Colour palette" && <AttentionDot />}
                  </span>
                  <span
                    className={`truncate ${title === "Colour palette" ? "text-warning" : "text-muted"}`}
                  >
                    {summary}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
      <figcaption className="mt-3 text-xs text-muted">
        Example profile, not a real account.
      </figcaption>
    </figure>
  );
}
