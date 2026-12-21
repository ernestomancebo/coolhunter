# Issue tracker: GitHub Issues

Issues for this repo live in GitHub Issues, driven through the `gh` CLI. The earlier beads tracker (`.beads/`, the `bd` CLI) is no longer used; its tickets are history, and new work goes to GitHub.

## Conventions

- Issues are numbered (`#69`). Status is open or closed. Priority and kind go in labels or the title; there is no P0–P4 field.
- Triage state is a label (see `triage-labels.md`).
- A big piece of work gets a tracking issue with a checklist; its parts are separate issues linked from the checklist, or pull requests that say `Part of #<n>`.
- File issues under the account that owns the repository, not a personal fork or a second account: issues cannot be moved between accounts afterwards.

## When a skill says "publish to the issue tracker"

`gh issue create --title "<title>" --body-file <file> --label <label>`

Use `--body-file` for anything longer than a line. Labels must exist before `--label` can use them.

## When a skill says "fetch the relevant ticket"

`gh issue view <number>` (add `--json title,body,labels,comments` for structured output).

## Other operations

- List / search: `gh issue list`, `gh issue list --search "<text>"`
- Comment: `gh issue comment <number> --body "<text>"`
- Label: `gh issue edit <number> --add-label <label>` / `--remove-label <label>`
- Close: `gh issue close <number>`; reopen: `gh issue reopen <number>`

## Wayfinding operations

Used by `/wayfinder`. Not yet exercised on GitHub.

- **Map**: a tracking issue whose body holds Notes / Decisions-so-far / Fog.
- **Child ticket**: a separate issue linked from the map's checklist, with the ticket type in a label (`research`/`prototype`/`grilling`/`task`).
- **Blocking**: say `Blocked by #<n>` in the body; unblocked means every blocker is closed.
- **Frontier**: the map's checklist items that are open, unblocked and unassigned.
- **Claim**: assign the issue to yourself before any work.
- **Resolve**: add the answer as a comment, close the issue, then append a pointer to the map's Decisions-so-far.
