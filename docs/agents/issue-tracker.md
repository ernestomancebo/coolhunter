# Issue tracker: beads (bd)

Issues for this repo live in beads (`.beads/`), driven through the `bd` CLI. GitHub Issues are not used, even though the remote is on GitHub.

## Conventions

- IDs look like `coolhunter-vision-xxx`. Priority is P0–P4; status is open / in_progress / deferred / closed.
- Triage state is a `bd` label (see `triage-labels.md`).
- Dependencies use `bd dep` / `bd link`; hierarchy uses `--parent` and `bd children`.

## When a skill says "publish to the issue tracker"

`bd create "<title>" -d "<description>" -p <0-4> -l <labels>`

For a long body use `--body-file <file>` (or `--stdin`). Use `--parent <id>` for child tickets and `--deps blocked-by:<id>` for blockers. `bd q` quick-captures and prints only the ID.

## When a skill says "fetch the relevant ticket"

`bd show <id>` (add `--json` for structured output). Comments: `bd comments <id>`.

## Other operations

- List / search: `bd list`, `bd search <text>`, `bd query ...`
- Comment: `bd comment <id> "<text>"`
- Label: `bd label add <id> <label>` / `bd label remove <id> <label>`
- Close: `bd close <id>`; reopen: `bd reopen <id>`

## Wayfinding operations

Used by `/wayfinder`. Inferred from `bd --help`; not yet exercised.

- **Map**: a parent issue whose description holds Notes / Decisions-so-far / Fog.
- **Child ticket**: `bd create --parent <map-id>`, with the ticket type in a label (`research`/`prototype`/`grilling`/`task`).
- **Blocking**: `--deps blocked-by:<id>`; unblocked means every blocker is closed.
- **Frontier**: `bd children <map-id>`, filtered to open, unblocked, unclaimed tickets (`bd ready` also surfaces unblocked work).
- **Claim**: set the issue in_progress before any work.
- **Resolve**: add the answer with `bd comment`, `bd close`, then append a pointer to the map's Decisions-so-far.
