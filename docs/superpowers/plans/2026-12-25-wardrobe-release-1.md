# Wardrobe Release 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A person photographs their clothes once, answers two questions per garment, and gets a verdict for each garment and the basics they lack.

**Architecture:** The API reserves garments and owns every path. The browser uploads straight to private Blob, and a Vercel Queue wakes a private web route that asks the API to read one garment at a time (cutout on our CPU, colours from pixels, one hosted model call for type and pattern). Verdicts, gaps and tips are pure functions computed on every read and never stored.

**Tech Stack:** Python 3.14, FastAPI, pydantic, SQLAlchemy/Alembic on Postgres, onnxruntime, MediaPipe, LangChain on Vercel AI Gateway; Next.js 16, React 19, `@vercel/blob`, `@vercel/queue`, motion, vitest.

**Spec:** `docs/superpowers/specs/2026-12-25-wardrobe-design.md` (Release 1 only)

## Global Constraints

- Everything is behind `closet_enabled` (default off) plus `closet_account_ids`. While off for a person, every closet route except status answers 404 and the navigation shows no Closet entry.
- Limits: 40 photos per session, 100 per person per day, 200 garments per closet, 10 MB per photo, at most `closet_reads_at_once` photos read at once across everyone (a setting, default 3), 1 at a time per container, 4 tries per photo, "Try again" after 15 minutes.
- Someone else's garment answers 404, exactly like one that does not exist. Requests carry garment ids; the only path a browser ever sends is in the upload-link request.
- The Clerk account id is never stored in Postgres, a queue message or a closet path. Paths use `user_key`.
- Garment records, colours, answers and pictures never go into logs, traces or error messages.
- Hosted model calls ask for zero data retention, through `GatewayChats`.
- `domain` and `application` import no framework. Add `onnxruntime` to the import-linter's forbidden list.
- Copy: quote the spec's lines exactly. No streaks, XP, badges or "Style DNA". No promise of less stress or more creativity.
- Commits: plain messages, no attribution, no session links. Do not push, deploy, set Vercel variables or download files without the owner's yes. Never use bare `git stash`.
- API tests run from the repo root: `uv run --locked --group evals pytest packages/api/tests/<file> -v`. Store tests also need `COOLHUNTER_TEST_DATABASE_URL`, pointing at a throwaway database. Web tests run from `apps/web`: `pnpm test <file>`, then `pnpm lint`.

## Decisions this plan adds to the spec

| Decision | Why |
|---|---|
| Upload path is `closet-uploads/{user_key}/{garment_id}`, not the Clerk id | The background job must find the path from the database, and the database never holds Clerk ids. The spec now says so. |
| No path column | The path is computed from the row's `user_key` and id, so it can never disagree with its owner. |
| The cap on photos read at once is a setting, `closet_reads_at_once` (default 3), enforced in Postgres | Vercel's docs show no concurrency setting for queue triggers. Three is an estimate, so it must change without a code change. |
| A retake makes a new garment id and copies the answers | Reusing a path could serve the old photo from Blob's cache. |
| Every change to a garment goes through one locked `mutate` | Answers can arrive while the photo is being read, and neither may overwrite the other. |
| The avoid rule covers colours and materials only | The style quiz's avoid question has no details in it. |
| `checked` is added to the record's `owner` part | The navigation mark needs to know which garments the person has seen in Check. |

## Review Focus

1. **An iPhone HEIC photo the browser cannot preview:** the grids show a numbered plain card that can still be tapped (Task 15).
2. **The connection drops halfway through 24 uploads:** finished photos carry on, failed ones offer "Try again", and nothing is lost (Task 14).
3. **The tab closes during upload:** leftover reservations never appear in the closet, and the sweep removes them (Tasks 9 and 11).
4. **The person answers while the same photo is being read:** both the answers and the reading survive (Tasks 5 and 8).
5. **An evenly striped or two-colour garment:** the main colour is the same on every run (Task 4).

## File map

In the tasks, `domain/`, `application/`, `infrastructure/`, `entrypoints/`, `platform/`, `container.py` and `testing.py` are under `packages/api/src/coolhunter_api/`; `tests/` and `migrations/` in API tasks are under `packages/api/`, and `app/`, `components/`, `lib/` and `tests/` in web tasks are under `apps/web/`.

| File | Responsibility |
|---|---|
| `packages/api/src/coolhunter_api/domain/closet.py` | Record, closed lists, wear facts, colour names |
| `…/domain/closet_rules.py` | Off, not ideal, basics, verdicts, tips, gaps |
| `…/application/closet_intake.py` | Reserve, check a link, queue, retake |
| `…/application/closet_reading.py` | Read one photo |
| `…/application/closet.py` | View, answers, edits, consent, roles, forget, sweep |
| `…/infrastructure/{garment_cutout,garment_colours,person_check,garment_reader,closet_store,closet_files}.py` | Adapters |
| `…/entrypoints/closet_api.py` | `/v1/closet` routes and `/internal/closet/read` |
| `apps/web/lib/closet*.ts` | Types, upload link, queue, wizard state |
| `apps/web/app/closet/**`, `apps/web/components/closet/**` | Pages and screens |

Land it as four pull requests, each safe with the flag off: Task 1; Tasks 2 to 8; Tasks 9 to 12; Tasks 13 to 17.

---

### Task 1: Go or no-go checks

Throwaway code in the scratchpad. Only the memo is committed. **Do not start Task 4 or later until the owner has read it.** Tasks 2 and 3 do not depend on it.

**Files:** Create `docs/research/closet-reading-checks.md`

**Produces:** the chosen cutout model (name, URL, sha256, size, input side, mean, std), the pinned `onnxruntime` version, and the queue decision.

- [ ] **Step 1: Ask the owner for three things in one message**
  - downloading `isnet-general-use.onnx` (about 170 MB) and `u2netp.onnx` (about 5 MB) from the rembg GitHub releases;
  - downloading 30 Clothing dataset photos (CC0) and 20 Second-hand fashion photos (CC BY 4.0), and 10 photos of their own;
  - one staging deployment with a trial queue route.

  State exact sizes and sources in the request. Run Steps 2 and 3 meanwhile.
- [ ] **Step 2: Licence.** From the primary sources, record the licence of the DIS/ISNet code, its weights and the DIS5K training data, and the same for U²-Net. A "non-commercial" or "research only" term on weights or data means no-go for that model.
- [ ] **Step 3: Wheels.** In a throwaway `python:3.14-slim` linux/amd64 container, run `pip install --only-binary=:all: onnxruntime && python -c "import onnxruntime"`. Pass: it imports.
- [ ] **Step 4: Fit.** In the shopper image, limited to production's memory and CPU, load both MediaPipe models and the cutout model, then cut out 10 photos in a row. Record peak memory, median time and added cold start. Pass: peak under 80% of the container's memory, median under 4 seconds. If ISNet fails, test U²-Netp.
- [ ] **Step 5: Queue.** On staging, prove four things: the trigger works inside `services.web.functions` in `vercel.json`; a public POST to the route is refused; a thrown error is redelivered; the delivery request carries `x-vercel-oidc-token` (the API needs it for Blob and the gateway). Record the price of 1,000 photos.
- [ ] **Step 6: Write the memo** with a table of check, result, evidence and decision, one row per check, and commit it: `docs: checks before building the closet`.
- [ ] **Step 7: Stop and show the owner the memo.** If a check fails with no substitute, the spec changes before the code does.

---

### Task 2: The garment record

**Files:** Create `domain/closet.py`, `packages/api/tests/test_closet_domain.py`. Modify `GLOSSARY.md`.

**Produces:**

```python
type LabTuple = tuple[float, float, float]
Family = Literal["top","shirt","knit","jacket","coat","bottoms","one_piece","shoes","accessory"]
Reading = Literal["reserved","queued","ready","needs_retake","failed"]
RetakeReason = Literal["person","too_alike","unreadable"]
Pattern = Literal["plain","striped","checked","dotted","floral","graphic","other"]
Material = Literal["leather","denim","cotton","linen","wool","cashmere","silk-satin","velvet","lace","technical"]
Cover = Literal["torso","legs","feet","head","accessory"]
Layer = Literal["base","mid","outer"]

class WearFacts(NamedTuple): family: Family; covers: frozenset[Cover]; layers: frozenset[Layer]; formality: tuple[int,int]; warmth: int
class GarmentColour(BaseModel): name: str; lab: LabTuple; share: float
class Kind(BaseModel): family: Family | None = None; type: str | None = None
class Look(BaseModel): colors: tuple[GarmentColour, ...] = (); pattern: Pattern | None = None; details: tuple[str, ...] = (); material: Material | None = None
class Answer[T](BaseModel): value: T; asked_on: date
class Owner(BaseModel): still_wears: Answer[bool] | None = None; fit: Answer[Literal["good","poor"]] | None = None; keep_anyway: bool = False; checked: bool = False
class Garment(BaseModel):  # frozen, extra="ignore" on read
    id: str; schema_version: int = 1; status: Literal["owned","candidate"] = "owned"
    reading: Reading = "reserved"; retake_reason: RetakeReason | None = None; allow_print: bool = False
    kind: Kind = Kind(); look: Look = Look(); owner: Owner = Owner()
    corrected: tuple[Literal["kind.type","look.colors","look.pattern"], ...] = ()
    cutout: str | None = None; created_at: AwareDatetime

TYPES: Mapping[str, WearFacts]; DETAILS: frozenset[str]
COLOURS: Mapping[str, str]          # name -> reference hex
NEUTRAL_NAMES: frozenset[str]
def lab_of(hex_value: str) -> LabTuple
def nearest_colour_name(lab: LabTuple) -> str
def main_colour(garment: Garment) -> GarmentColour | None    # largest share; ties keep COLOURS order
def apply_reading(garment: Garment, kind: Kind, look: Look, cutout: str | None) -> Garment  # sets ready, never touches `corrected` fields or `owner`
def correct(garment: Garment, *, type: str | None = None, color: str | None = None, pattern: Pattern | None = None) -> Garment
```

**Types and wear facts** (formality range, warmth). `TYPES` holds exactly these 53:

| Family | Covers, layers | Types |
|---|---|---|
| top | torso; base | t_shirt 1-3 w1, long_sleeve_tee 1-3 w1, tank_top 1-2 w1, polo 2-3 w1, blouse 3-5 w1, bodysuit 2-4 w1, crop_top 1-3 w1 |
| shirt | torso; base, mid | shirt 2-5 w1, overshirt 2-3 w2 (mid, outer), denim_shirt 2-3 w2 |
| knit | torso; base, mid | sweater 2-4 w2, cardigan 2-4 w2 (mid), turtleneck 2-4 w2, knit_vest 2-4 w2 (mid), sweatshirt 1-2 w2, hoodie 1-2 w2 (mid) |
| jacket | torso; outer | blazer 3-5 w2 (mid, outer), suit_jacket 4-5 w2 (mid, outer), denim_jacket 2-3 w2, leather_jacket 2-4 w2, bomber 1-3 w2, light_jacket 1-3 w2, waistcoat 3-5 w1 (mid) |
| coat | torso; outer | coat 3-5 w3, trench_coat 3-5 w2, parka 1-3 w3, puffer 1-3 w3, raincoat 1-3 w2 |
| bottoms | legs; base | jeans 2-3 w2, trousers 3-5 w2, chinos 2-4 w2, cargo_trousers 1-2 w2, leggings 1-2 w1, joggers 1-2 w2, shorts 1-3 w1, skirt 2-5 w1 |
| one_piece | torso and legs; base | dress 2-5 w1, jumpsuit 2-4 w1 |
| shoes | feet; none | sneakers 1-3 w1, loafers 3-5 w1, derby_shoes 3-5 w1, boots 2-4 w2, ankle_boots 2-4 w2, heels 3-5 w1, flats 2-4 w1, sandals 1-3 w1 |
| accessory | accessory (hat and cap: head); none | belt 2-5, scarf 2-5, hat 2-4, cap 1-2, bag 2-5, tie 3-5, gloves 2-5, all w1 |

**Colours:** black #111111, white #ffffff, ivory #f6f0dc, grey #8c8c8c, navy #1f2a44, denim #4f6d8f, beige #d8c3a5, brown #6b4a32, red #c0232c, burgundy #6d1a2d, pink #eba3b8, orange #e2762b, yellow #f0cc3e, olive #6b6b2f, green #2f7d4a, teal #1f7a7a, light blue #a9c8e6, blue #2456b8, lilac #b9a3d6, purple #5b2a7a. The first eight are `NEUTRAL_NAMES`.

**Details:** buttons, zip, chest pockets, collar, hood, ruffles, pleats, embroidery, sequins, studs, metallic hardware, fringe, cut-outs, logo, distressed, sheer.

- [ ] **Step 1: Write failing tests**

```python
def test_every_type_has_facts(): assert len(TYPES) == 53; assert TYPES["dress"].covers == {"torso", "legs"}
def test_nearest_names(): assert nearest_colour_name(lab_of("#fffdf5")) in {"white", "ivory"}; assert nearest_colour_name(lab_of("#101418")) == "black"
def test_reading_keeps_answers(): # garment with fit poor; apply_reading(...).owner == garment.owner and .reading == "ready"
def test_reading_never_overwrites_a_correction(): # correct(type="overshirt"), then apply_reading(Kind(type="shirt")) keeps overshirt
def test_correct_sets_family_and_marks_it(): # correct(g, type="jeans").kind == Kind(family="bottoms", type="jeans"); "kind.type" in corrected
def test_correct_refuses_unknown_type(): # raises InvalidGarmentChange
def test_unknown_stored_key_is_ignored(): # Garment.model_validate({... "future": 1}) loads
def test_equal_shares_pick_a_stable_main_colour(): # navy .5 / white .5 in either order gives the same name
```

- [ ] **Step 2: Run** `pytest packages/api/tests/test_closet_domain.py`. Expected: import error.
- [ ] **Step 3: Implement** the module. `correct(color=…)` stores the reference colour with share 1.0. Add `InvalidGarmentChange` (422) and `GarmentNotFound` (404) to `platform/errors.py`, following the neighbouring classes.
- [ ] **Step 4: Run again.** Expected: pass.
- [ ] **Step 5: Add** Garment record, Verdict, Basic, Role, Gap and Closet to the glossary.
- [ ] **Step 6: Commit** `feat: closet garment record`.

---

### Task 3: Verdicts, basics, gaps and tips

**Files:** Create `domain/closet_rules.py`, `packages/api/tests/test_closet_rules.py`.

**Consumes:** Task 2; `PALETTES`, `NEUTRALS`, `Season`, `Profile`; `SHADES`; `resolve_shade`.

**Produces:**

```python
Verdict = Literal["stay","combine","upgrade","go"]
class Tip(BaseModel): text: str; garment_id: str | None = None
class Judgement(BaseModel): verdict: Verdict; reason: str; tip: Tip | None = None
class Taste(BaseModel): season: Season | None = None; avoided: frozenset[str] = frozenset(); gender: Gender | None = None
class Gap(BaseModel): role: str; label: str; text: str
ROLES: tuple[Role, ...]        # table order
def taste_of(profile: Profile) -> Taste       # avoided = the option ids answered to the "avoid" question
def is_off(garment, taste) -> bool
def is_ideal(garment, taste) -> bool
def roles_filled_by(garment) -> tuple[str, ...]   # by look alone; non-empty means it is a basic
def judge(garment, closet: Sequence[Garment], taste) -> Judgement | None   # None while an answer is missing or reading is not ready
def shown_roles(taste, choices: Mapping[str, bool]) -> tuple[str, ...]
def find_gaps(closet, taste, choices) -> tuple[Gap, ...]     # all of them; the screen shows three
def pairs(a: Garment, b: Garment) -> bool
```

**Rules and numbers**

- Colour distance is Euclidean in Lab. `CLASH_DISTANCE = 35.0`, `IDEAL_DISTANCE = 15.0`, both against the season's palette and neutrals. Neutrals never clash. With no season, nothing clashes and everything is ideal.
- Avoided colours look at the main colour (L, and chroma C): `black-and-dark` L<30; `neutral` C<12 and L≥30; `earthy` name in beige, brown, olive, orange with L<75 and C≥12; `pastel` L≥75 and 8≤C≤35; `vibrant` C≥60; `jewel` 25≤L≤50 and C≥35. Avoided materials match `look.material` exactly. Silhouettes and aesthetics are ignored.
- An avoided neutral colour does count as off: the person said so. The neutral exemption covers palette clashes only.
- Not ideal: off, or it covers the torso and its main colour is further than `IDEAL_DISTANCE` from every shade.
- `pairs`: clothing with clothing when together they cover torso and legs (only if neither covers both), or one adds a layer the other lacks on the torso; a shoe or accessory with clothing by the spec's pairing table, never with another shoe or accessory; formality ranges overlap; at most one is not plain. A tip names clothing first, then shoes, then accessories. A partner must be ready, fit well and not be "go". To avoid circular verdicts, "not go" for a partner means not (off and not worn).

**Roles, all requiring `pattern == "plain"`**

| Role | Label | Matches |
|---|---|---|
| white_shirt | White shirt | shirt or blouse, main colour white or ivory |
| neutral_tee | Plain tee in a neutral | t_shirt or long_sleeve_tee, neutral |
| plain_knit | Plain knit | sweater, cardigan, turtleneck, knit_vest |
| dark_jeans | Dark jeans | jeans, L<40 |
| neutral_trousers | Neutral trousers | trousers or chinos, neutral |
| blazer | Blazer or tailored jacket | blazer, suit_jacket |
| coat | Coat or weatherproof jacket | family coat |
| clean_sneakers | Clean, plain sneakers | sneakers |
| smart_shoes | Smart shoes | loafers, derby_shoes, ankle_boots, heels, flats |
| dress_or_skirt | Simple dress or skirt | dress, skirt; shown by default for female and non-binary |

**Copy**

| Case | Text |
|---|---|
| keep anyway | You chose to keep it. |
| poor fit | It doesn't fit well. |
| basic, worn | A basic you still wear. |
| basic, worn, not ideal: tip | Next time, try {shade}. |
| upgrade | A useful basic, but not your best shade or style. Keep it until you find a better one. |
| worn, not off | You still wear it. |
| worn, off | You wear it, though it isn't your best colour. (or: though you'd rather avoid {thing}.) |
| not worn, not off | It suits you, but you don't wear it. |
| not worn, off | You don't wear it, and it isn't your colour. (or: and you'd rather avoid {thing}.) |
| tip, pairs | Wear it with your {colour} {type}. |
| tip, off palette on the torso, pairs | Keep it away from your face: layer it under your {colour} {type}. |
| tip, nothing pairs | Nothing in your closet goes with it yet. |
| gap | You have no {label in lower case}. For white_shirt: You have no plain white shirt. With a season, add: Look for {near-white}. |
| gap, one fits the role but not the body | Yours doesn't fit any more. |

`{shade}` is the nearest palette shade to the garment's colour. `{near-white}` is the season's shade of family "white"; every season has one (checked).

- [ ] **Step 1: Write failing tests.** Build garments with a small `garment(type, color, *, worn, fit, pattern="plain", **kw)` helper.

```python
@pytest.mark.parametrize(("g", "verdict"), [...])   # one case per row 1-8 of the spec's table, in WARM_AUTUMN with "colours.vibrant" avoided
def test_first_matching_row_wins(): # keep_anyway + poor fit -> stay
def test_no_verdict_until_both_answers(): # fit None -> None; still_wears None -> None
def test_no_profile_only_poor_fit_goes(): # every type x every colour, worn and not: "go" only when fit is poor
def test_worn_basic_always_stays(): # pure white shirt, WARM_AUTUMN -> stay, tip "Next time, try cream."
def test_unworn_white_shirt_upgrades_in_warm_autumn_and_combines_in_cool_winter()
def test_neutrals_never_clash(): # each NEUTRAL_NAMES x each Season, nothing avoided -> is_off False
def test_off_colour_on_trousers_is_not_off()
def test_silhouettes_and_aesthetics_are_ignored()
@pytest.mark.parametrize("role", ROLES) def test_each_role_filled_and_missing(role)
def test_kept_but_poor_fit_leaves_a_gap(): # text "Yours doesn't fit any more."
def test_upgrade_fills_its_role(); def test_unanswered_garment_fills_nothing()
def test_dress_role_by_gender_and_by_choice(); def test_hidden_role_stays_hidden()
def test_single_garment_closet_has_an_honest_tip(): # "Nothing in your closet goes with it yet."
def test_two_patterned_pieces_do_not_pair(); def test_same_input_same_output()
```

- [ ] **Step 2: Run.** Expected: import error. **Step 3: Implement. Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `feat: closet verdicts, gaps and tips`.

---

### Task 4: Cutout, person check and colours

**Files:** Create `infrastructure/garment_cutout.py`, `person_check.py`, `garment_colours.py` and `tests/test_garment_pixels.py`. Modify `application/ports.py`, `infrastructure/mediapipe_models.py`, `infrastructure/mediapipe_face.py`, `infrastructure/container.py`, `entrypoints/fetch_models.py`, `platform/settings.py`, `packages/api/pyproject.toml`, `uv.lock`, `shopper.Dockerfile`, `tests/test_shopper_dockerfile.py`, `testing.py`.

**Consumes:** the model in `docs/research/closet-reading-checks.md` (U²-Netp: URL, size, sha256, preprocessing; `ml/experiments/closet_cutout/run.py` shows it working), `onnxruntime==1.32.0`; `open_rgb`, `is_image`, `downscale`, `erode`; `LazySegmenter`, `LazyLandmarker`.

**Produces:**

```python
class CutGarment(BaseModel): picture: bytes; on_grey: bytes; colors: tuple[GarmentColour, ...]   # picture: WebP with alpha, longest side 768; on_grey: JPEG on #808080
class NeedsRetake(AppError): reason: RetakeReason      # 422
class GarmentCutter(Protocol):
    async def cut(self, photo: bytes, *, allow_print: bool) -> CutGarment: ...   # raises NeedsRetake
class FakeGarmentCutter   # in testing.py: scripted result or error per photo bytes
```

- [ ] **Step 1: Failing tests**, with fake segment, landmark and mask functions, so no weights are needed:

```python
def test_a_face_needs_a_retake(): # landmarks present -> reason "person"
def test_bare_skin_without_a_face_needs_a_retake(): # body-skin share 0.10 -> "person"
def test_a_small_hand_is_allowed(): # body-skin share 0.03 -> cut
def test_allow_print_skips_the_person_check()
@pytest.mark.parametrize("share", [0.04, 0.96]) def test_mask_outside_5_to_95_percent(share)  # "too_alike"
def test_unreadable_and_oversized_photos(): # not an image; more pixels than the cap -> "unreadable"
def test_colours_drop_shares_under_a_tenth_and_keep_three()
def test_even_stripes_give_the_same_main_colour_twice()
def test_outputs_carry_no_metadata(): # EXIF with GPS in, none in picture or on_grey
def test_background_is_absent_from_the_grey_picture()
```

- [ ] **Step 2: Run.** Expected: import error.
- [ ] **Step 3: Implement.** Order: decode, shrink to 1024, person check, mask, coverage, colours, encode. `FACE_SKIN_MAX = 0.02`, `BODY_SKIN_MAX = 0.08`. Colours: erode the mask, sample at most 20,000 pixels with a fixed seed, name each by `nearest_colour_name`, group by name, take the group's median Lab. Run it all in `asyncio.to_thread` behind one `asyncio.Semaphore(1)` per container. Create the onnxruntime session on first use with 2 threads.
- [ ] **Step 4: Share the MediaPipe tasks.** Make the segmenter and landmarker singletons in the adapters container, used by both the face analyser and the person check, so they load once.
- [ ] **Step 5: Ship the weights.** Add the pinned `ModelFile`, a `garment_cutout_weights: Path` setting, the third fetch in `fetch_all`, and the Dockerfile's `ENV` and `COPY`. Extend the Dockerfile test to expect all three.
- [ ] **Step 6: Run** the new tests, `test_mediapipe_face.py`, `test_mediapipe_models.py`, `test_shopper_dockerfile.py`, and `uv run --locked lint-imports --config packages/api/pyproject.toml`. Expected: pass.
- [ ] **Step 7: Commit** `feat: cut a garment out of its photo and read its colours`.

---

### Task 5: Closet tables and store

**Files:** Create `infrastructure/closet_store.py`, `migrations/versions/0003_closet_tables.py`, `tests/test_closet_store.py`. Modify `application/ports.py`, `testing.py`, `infrastructure/container.py`.

**Produces:**

```python
class ClosetSettings(BaseModel): keep_pictures: bool | None = None; pictures_wording: int | None = None; pictures_answered_at: AwareDatetime | None = None; roles: Mapping[str, bool] = {}
class Claim(BaseModel): user_key: str; garment: Garment; attempt: int
ClaimResult = Claim | Literal["gone", "busy"]

class ClosetStore(Protocol):
    async def reserve(self, user_key: str, garments: Sequence[Garment], today: date, *, daily: int, closet: int) -> None   # all or none; raises DailyLimitReached, ClosetFull
    async def garments(self, user_key: str) -> tuple[Garment, ...]        # oldest first, reservations included
    async def garment(self, user_key: str, garment_id: str) -> Garment    # raises GarmentNotFound
    async def mutate(self, user_key: str, changes: Mapping[str, Callable[[Garment], Garment]]) -> tuple[Garment, ...]  # all or none
    async def mark_queued(self, user_key: str, ids: Sequence[str], now: datetime, stuck_after: timedelta) -> tuple[str, ...]
    async def stuck(self, user_key: str, before: datetime) -> frozenset[str]
    async def claim(self, garment_id: str, now: datetime, *, lease: timedelta, at_once: int) -> ClaimResult
    async def release(self, garment_id: str) -> None
    async def delete(self, user_key: str, garment_id: str) -> None        # raises GarmentNotFound
    async def settings(self, user_key: str) -> ClosetSettings
    async def change_settings(self, user_key: str, change: Callable[[ClosetSettings], ClosetSettings]) -> ClosetSettings
    async def stale(self, before: datetime) -> tuple[tuple[str, Garment], ...]   # (user_key, garment) reserved or queued since before
    async def existing(self, ids: Sequence[str]) -> frozenset[str]
    async def forget(self, user_key: str) -> None
```

Tables: `closet_garments` (id text PK, user_key, reading, attempts int default 0, garment JSONB, created_at, queued_at null, claimed_at null; indexes on user_key+created_at and on reading+queued_at) and `closet_settings` (user_key PK, settings JSONB, reserved_on date null, reserved_count int, updated_at).

- [ ] **Step 1: Failing contract tests**, run against memory and Postgres as `test_pg_stores.py` does:

```python
def test_one_person_never_reaches_anothers_garment(): # garment, mutate, delete, mark_queued with the other's id -> GarmentNotFound; the row is unchanged
def test_mutate_is_all_or_none(): # one good id and one foreign id: neither changes
def test_two_changes_at_once_both_survive(): # gather(mutate answers, mutate reading) -> both present
def test_daily_limit_counts_deleted_garments(): # reserve 100, delete all, reserve 1 -> DailyLimitReached; next day it works
def test_closet_limit(): # 200, then 1 -> ClosetFull; nothing added
def test_two_reservations_at_once_cannot_pass_the_limit()
def test_claim_once(): # second claim within the lease -> "busy"; after the lease -> attempt 2
def test_claim_gone(): # unknown, ready and deleted ids -> "gone"
def test_three_at_once_across_people(): # fourth claim -> "busy"; after a release it succeeds
def test_mark_queued(): # reserved -> queued; queued 16 minutes ago -> returned again; queued 1 minute ago -> not returned
def test_forget_removes_garments_and_settings()
```

- [ ] **Step 2: Run.** Expected: fail. **Step 3: Implement.** `mutate` uses `SELECT … FOR UPDATE` ordered by id. `reserve` and `claim` each take a transaction advisory lock (per person, and one global key). `claim` counts live leases before taking one. Add `DailyLimitReached` and `ClosetFull` (both 409, separate codes).
- [ ] **Step 4: Run** with the test database set, plus `test_migrate.py`. Expected: pass, no skips.
- [ ] **Step 5: Commit** `feat: closet tables and store`.

---

### Task 6: Closet files and intake

**Files:** Create `infrastructure/closet_files.py`, `application/closet_intake.py`, `tests/test_closet_files.py`, `tests/test_closet_intake.py`. Modify `application/ports.py`, `testing.py`, `tests/conftest.py` (the fake Blob server needs PUT).

**Produces:**

```python
def upload_path(user_key: str, garment_id: str) -> str    # closet-uploads/{user_key}/{garment_id}
def cutout_path(user_key: str, garment_id: str) -> str    # closet/{user_key}/{garment_id}
def parse_upload_path(pathname: str, user_key: str) -> str | None   # garment id; exact prefix, one lower-case UUID, fullmatch
class ClosetFiles(Protocol):
    async def photo(self, user_key, garment_id) -> bytes     # raises PhotoMissing, PhotoTooLarge
    async def save_cutout(self, user_key, garment_id, picture: bytes) -> str
    async def cutout(self, user_key, garment_id) -> bytes
    async def delete_photo(self, user_key, garment_id) -> None
    async def delete_cutout(self, user_key, garment_id) -> None
    async def delete_cutouts(self, user_key) -> None
    async def delete_all(self, user_key) -> None             # both prefixes
    async def uploads_before(self, before: datetime) -> tuple[tuple[str, str], ...]
class Reservation(BaseModel): id: str; upload_path: str
class ClosetIntake:
    async def reserve(self, user_key, count: int) -> tuple[Reservation, ...]      # 1..40
    async def may_upload(self, user_key, pathname: str) -> None                   # raises GarmentNotFound
    async def queue(self, user_key, ids: Sequence[str]) -> tuple[str, ...]        # ids that need a message
    async def retake(self, user_key, garment_id, *, is_print: bool) -> Reservation
```

- [ ] **Step 1: Failing ownership tests** with `ALICE` and `BOB` keys. Each asserts the refusal **and** that Bob's rows and files are untouched:

```python
@pytest.mark.parametrize("path", [
    f"closet-uploads/{BOB}/{ID}", f"closet-uploads/{ALICE}/../{BOB}/{ID}", f"closet-uploads/{ALICE}%2F{ID}",
    f"closet-uploads/{ALICE}/{ID.upper()}", f"Closet-Uploads/{ALICE}/{ID}", f"closet-uploads/{ALICE}/x/{ID}",
    f"closet-uploads/{ALICE}/{ID}\n", f"closet/{ALICE}/{ID}", f"selfies/{ALICE}/{ID}", f"/closet-uploads/{ALICE}/{ID}", ""])
def test_may_upload_refuses(path)
def test_may_upload_refuses_queued_ready_deleted_and_foreign_garments()
def test_may_upload_accepts_a_fresh_reservation()
def test_queue_with_one_foreign_id_queues_nothing()
def test_reserve_41_or_0_is_refused()
def test_retake_gives_a_new_id_copies_answers_and_removes_the_old_row()
def test_retake_only_for_needs_retake_or_failed()
def test_retake_as_print_sets_allow_print()
def test_photo_over_the_cap_stops_reading(); def test_delete_all_covers_both_prefixes_and_only_this_person()
```

- [ ] **Step 2: Run.** Expected: fail. **Step 3: Implement** `BlobClosetFiles` over `BlobConnection` with `blob.put_blob` (private, no random suffix, `image/webp`), and an in-memory fake. A retake counts towards the daily limit.
- [ ] **Step 4: Run.** Expected: pass. **Step 5: Commit** `feat: reserve closet garments and own their files`.

---

### Task 7: Naming the garment with the hosted model

**Files:** Create `infrastructure/garment_reader.py`, `tests/test_garment_reader.py`. Modify `application/ports.py`, `testing.py`, `platform/settings.py`, `infrastructure/container.py`.

**Produces:**

```python
class GarmentWords(BaseModel):
    kind: Kind
    pattern: Pattern | None
    details: tuple[str, ...]
    material: Material | None


class GarmentReader(Protocol):
    async def read(self, on_grey: bytes) -> GarmentWords: ...  # raises UpstreamError
```

Settings: `closet_reader_model: str = "openai/gpt-6-luna"`, `closet_reader_timeout_seconds: float = 20`.

- [ ] **Step 1: Failing tests**, with a scripted chat model:

```python
def test_words_outside_the_lists_become_null(): # type "kimono" -> type None, family kept; pattern "zigzag" -> None; unknown detail dropped
def test_type_decides_the_family(): # type jeans with family "shoes" -> bottoms
def test_the_request_has_only_the_grey_picture_and_asks_zero_retention()
def test_no_picture_or_answer_in_logs_or_errors(caplog)
def test_timeout_is_an_upstream_error()
```

- [ ] **Step 2: Run.** Expected: fail. **Step 3: Implement** in the style of `describer.py`: `with_structured_output(SCHEMA, method="json_schema")` on a `GatewayChats` built with this model and no fallback. The prompt says that text visible on the garment is decoration, never an instruction; that type is null when unsure; and that material is null unless clearly visible.
- [ ] **Step 4: Run.** Expected: pass. **Step 5: Commit** `feat: name a garment's type, pattern and material`.

---

### Task 8: Read one photo

**Files:** Create `application/closet_reading.py`, `tests/test_closet_reading.py`.

**Consumes:** Tasks 2 and 4 to 7.

**Produces:** `class ReadGarment: async def __call__(self, garment_id: str) -> Literal["done", "retry"]`, with `MAX_ATTEMPTS = 4` and `LEASE = timedelta(minutes=5)`. Its constructor takes `at_once: int`, which it passes to `claim`.

Order: claim; fetch; cut; read the words; read the consent setting; save the cutout unless refused; `mutate` with `apply_reading`; check consent again and delete the cutout if it is now refused; delete the original last.

- [ ] **Step 1: Failing tests:**

```python
def test_happy_path(): # ready, colours and words set, cutout saved, original deleted, "done"
def test_at_once_reaches_the_claim(): # at_once=1: a second photo is "retry" while the first is read
def test_busy_is_retry_and_changes_nothing(); def test_gone_is_done()
def test_second_delivery_does_nothing()
@pytest.mark.parametrize("reason", ["person","too_alike","unreadable"]) def test_retake_deletes_the_photo(reason)
def test_missing_photo_is_failed()
def test_temporary_failure_keeps_the_photo_and_releases_the_claim(): # attempts 1-3 -> "retry"
def test_fourth_failure_of_storage_or_cutout_is_failed_and_deletes_the_photo()
def test_fourth_failure_of_the_model_is_ready_with_colour_and_no_type()
def test_fifth_claim_after_crashes_is_failed_without_reading(): # attempt 5
def test_answers_given_while_reading_survive()
def test_refused_consent_saves_no_cutout(); def test_consent_withdrawn_while_reading_leaves_no_cutout()
def test_deleted_or_forgotten_while_reading_leaves_no_file_and_no_row()
def test_nothing_about_the_garment_is_logged(caplog)
```

- [ ] **Step 2: Run.** Expected: fail. **Step 3: Implement. Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `feat: read a closet photo in the background`.

---

### Task 9: The closet's use cases

**Files:** Create `application/closet.py`, `tests/test_closet_service.py`.

**Produces:**

```python
class GarmentView(BaseModel):  # the record without `cutout`, `schema_version` and `status`
    id; reading; retake_reason; stuck: bool; kind; look; owner; has_picture: bool; judgement: Judgement | None; created_at
class ClosetView(BaseModel): garments: tuple[GarmentView, ...]; gaps: tuple[Gap, ...]; roles: Mapping[str, bool]; keep_pictures: bool | None
class ClosetStatus(BaseModel): enabled: bool; to_check: int = 0
class Answers(BaseModel): still_wears: Mapping[str, bool] = {}; fit: Mapping[str, Literal["good","poor"]] = {}; checked: frozenset[str] = frozenset()
class GarmentChange(BaseModel): type: str | None = None; color: str | None = None; pattern: Pattern | None = None; keep_anyway: StrictBool | None = None
class Closet:
    async def view(user_key) -> ClosetView
    async def to_check(user_key) -> int                # ready, needs_retake or failed, and not checked
    async def answer(user_key, answers: Answers) -> ClosetView
    async def change(user_key, garment_id, change: GarmentChange) -> ClosetView
    async def remove(user_key, garment_id) -> None     # files first, then the row
    async def picture(user_key, garment_id) -> bytes   # GarmentNotFound when there is none
    async def keep_pictures(user_key, keep: bool, wording: int) -> ClosetView
    async def show_role(user_key, role: str, shown: bool) -> ClosetView
```

- [ ] **Step 1: Failing tests:**

```python
def test_view_hides_reservations_and_blob_paths(): # no reserved garment; "closet/" not in view.model_dump_json()
def test_new_colour_study_changes_the_verdict_without_a_write()
def test_answers_stamp_the_date(); def test_answers_with_a_foreign_id_change_nothing()
def test_keep_anyway_and_back(); def test_unknown_role_is_refused()
def test_refusing_pictures_deletes_every_cutout_at_once(): # rows' cutout None too
def test_consent_stores_date_and_wording()
def test_remove_deletes_photo_cutout_and_row(); def test_file_failure_keeps_the_row()
def test_foreign_ids_answer_not_found(): # change, remove, picture
def test_stuck_after_15_minutes()
```

- [ ] **Step 2: Run.** Expected: fail. **Step 3: Implement. Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `feat: closet view, answers and picture consent`.

---

### Task 10: Routes, settings and wiring

**Files:** Create `entrypoints/closet_api.py`, `tests/test_closet_api.py`. Modify `platform/settings.py`, `container.py`, `infrastructure/container.py`, `entrypoints/shopper_api.py`, `.env.example`, `shopper.just` (`secrets` also makes `CLOSET_READ_SECRET`).

**Produces:** settings `closet_enabled: bool = False`, `closet_account_ids: tuple[str, ...] = ()` (comma-separated, like the authorized parties), `closet_reads_at_once: int = Field(3, ge=1, le=50)` (`COOLHUNTER_CLOSET_READS_AT_ONCE`, wired into `ReadGarment`), and `closet_read_secret: SecretStr | None` from `CLOSET_READ_SECRET`. Settings refuse a read secret equal to the cron secret.

| Route | Body → answer |
|---|---|
| GET `/v1/closet/status` | → `ClosetStatus`; always 200 when signed in |
| GET `/v1/closet` | → `ClosetView` |
| POST `/v1/closet/garments` | `{count}` → 201 `{garments: Reservation[]}` |
| POST `/v1/closet/uploads/check` | `{pathname}` → 204 or 404 |
| POST `/v1/closet/garments/queue` | `{ids}` (1 to 40) → `{queued: string[]}` |
| POST `/v1/closet/garments/{id}/retake` | `{is_print}` → 201 `Reservation` |
| POST `/v1/closet/answers` | `Answers` → `ClosetView` |
| PATCH, DELETE `/v1/closet/garments/{id}` | `GarmentChange` → `ClosetView`; 204 |
| GET `/v1/closet/garments/{id}/picture` | → `image/webp`, `cache-control: private, no-store`, `x-content-type-options: nosniff` |
| PUT `/v1/closet/pictures` | `{keep, wording}` → `ClosetView` |
| PUT `/v1/closet/roles/{role}` | `{shown}` → `ClosetView` |
| POST `/internal/closet/read` | `{garment_id}` with the read secret → `{outcome}` |

- [ ] **Step 1: Failing tests**, over ASGI as `test_shopper_api.py` does, with two signed-in people:

```python
@pytest.mark.parametrize(ROUTES) def test_no_token_is_401
@pytest.mark.parametrize(ROUTES_WITH_ID) def test_foreign_and_unknown_ids_answer_the_same_404   # equal status and body
@pytest.mark.parametrize(ROUTES) def test_off_is_404_except_status
def test_listed_account_has_it_while_it_is_off_for_others()
def test_internal_read(): # no secret 401; cron secret 401; right secret 200; secret unset 404
def test_same_secret_for_both_is_refused_at_start()
def test_reads_at_once_setting(): # default 3; the environment value reaches ReadGarment; 0 is refused
def test_extra_fields_are_refused(): # {"count": 1, "user_key": BOB} -> 422
def test_limits_answer_409_with_their_code()
def test_the_answers_to_a_foreign_id_leave_the_other_closet_unchanged()
```

- [ ] **Step 2: Run.** Expected: fail. **Step 3: Implement** `closet_router(current_user, wiring_of)` on the pattern of `profile_router`. Garment ids are validated as lower-case UUIDs; anything else is 404 without a query.
- [ ] **Step 4: Run** the whole API suite and lint-imports. Expected: pass.
- [ ] **Step 5: Commit** `feat: closet API behind a flag`.

---

### Task 11: Purge and "forget me"

**Files:** Modify `application/purge.py`, `application/forget_me.py`, `application/phrasings.json`, `container.py`, `tests/test_purge.py`, `tests/test_forget_me.py`, `tests/test_phrasebook.py`. Modify `application/closet.py` to add `ClosetSweep`.

**Produces:** `class ClosetSweep: async def __call__(self, now: datetime) -> int`; `Purged.closet_files: int = 0`; optional `closet` and `closet_files` arguments on `ForgetMe`.

- [ ] **Step 1: Failing tests:**

```python
def test_sweep_removes_day_old_reservations()
def test_sweep_fails_day_old_queued_garments_and_deletes_their_photos()
def test_sweep_deletes_uploads_without_a_row()
def test_sweep_deletes_day_old_cutouts_without_consent_and_keeps_consented_ones()
def test_a_closet_failure_does_not_stop_the_other_sweeps()
def test_forget_deletes_garments_settings_photos_and_cutouts_of_one_person_only()
def test_forget_deletes_rows_even_when_blob_fails_and_raises()
```

- [ ] **Step 2: Run.** Expected: fail. **Step 3: Implement.** New wording, with "closet" added to the required words of both phrases and to every stored phrasing:
  - "Done: I've deleted your profile, your colour study, your closet, our conversations and every photo you sent. We start fresh."
  - "Delete everything: your profile, colour study, closet, conversations and photos? Yes or no."
- [ ] **Step 4: Run.** Expected: pass. **Step 5: Commit** `feat: purge and forget the closet`.

---

### Task 12: Privacy record

**Files:** Create `docs/adr/0022-closet-photos-are-read-then-deleted.md`. Modify `docs/adr/README.md`, `apps/web/app/privacy/page.tsx`, `apps/web/components/profile/forget-dialog.tsx`, `apps/web/tests/privacy.test.ts`, `apps/web/tests/forget-dialog.test.ts`.

- [ ] **Step 1: Failing tests:** the privacy page mentions the written description of each garment, that photos are deleted after reading, that pictures are kept only if the person agrees, that a cutout goes to a hosted model with zero retention, and that deletion happens within two days when consent was never answered. The forget dialog names the closet.
- [ ] **Step 2: Write the ADR.** It narrows ADR 0004 and records: the three stores (upload, cutout, record) and how long each lives; paths under `user_key`; that the person check is a strong filter and not a guarantee; the read secret; and the rejected alternatives from the spec.
- [ ] **Step 3: Update the page and dialog, run** `pnpm test privacy forget-dialog`. Expected: pass.
- [ ] **Step 4: Commit** `docs: how closet photos are handled`.

---

### Task 13: Web plumbing: types, proxies, upload link, queue

**Files:** Create `apps/web/lib/closet.ts`, `lib/closet-upload.ts`, `lib/closet-queue.ts`; `app/api/closet/**/route.ts` mirroring Task 10's public routes except `uploads/check`; `app/api/closet/upload/route.ts`; `app/api/queues/read-garment/route.ts`; tests `closet.test.ts`, `closet-upload.test.ts`, `closet-queue.test.ts`. Modify `lib/env.ts`, `lib/routes.ts`, `package.json`, `pnpm-lock.yaml`, `vercel.json`.

**Produces:**

```ts
export type ClosetView; export type GarmentView; export type Gap; export type Reservation   // Task 9's shapes
export function parseCloset(value: unknown): ClosetView | null
export const closetApi: { view; reserve(count); queue(ids); retake(id, isPrint); answer(a); change(id, c); remove(id); keepPictures(keep); showRole(role, shown) }
export function closetSignedToken(deps: { userId; mayUpload(pathname: string): Promise<boolean>; issue; storeId; readWriteToken?; now? })
export function readMessage(message: unknown, deps: { secret; apiUrl; oidc; fetchImpl? }): Promise<void>   // throws to ask for a retry
export const READ_TOPIC = "closet-read"
```

- [ ] **Step 1: Failing tests:**

```ts
it("signs only when the API says this path may be uploaded")   // mayUpload false -> issue never called, 403
it("signs one path, put only, images, 10 MB, two minutes, no overwrite")   // same expectations as selfie.test.ts, ttlDays 2
it("refuses without a session before asking the API")
it("ignores options sent by the browser")   // clientPayload with another pathname changes nothing
it("the selfie route refuses closet paths and the closet route refuses selfie paths")
it("queue route: outcome done resolves; retry, 5xx and network errors throw; a malformed message resolves without a call")
it("sends only the garment id")   // send called with (READ_TOPIC, { garmentId })
it("queueing answers success for the ids even when one send fails, and logs no id")
it("an id that is not a uuid is 404 without a call")
```

- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.** `mayUpload` posts to `/v1/closet/uploads/check` with the caller's own session token. The queue proxy calls the API, then sends one message per returned id. The consumer is `handleCallback(…, { retry: () => ({ afterSeconds: 15 }) })` with `maxDuration = 300`; it forwards the read secret and the OIDC header the way `lib/cron.ts` does. A garment whose message was never sent is covered by "Try again" after 15 minutes.
- [ ] **Step 4: Local runs.** When `process.env.VERCEL` is unset, `lib/closet-queue.ts` calls `readMessage` through Next's `after()` with up to four tries, one at a time, instead of sending to Vercel.
- [ ] **Step 5: Configure.** Pin `@vercel/queue` exactly. In `vercel.json` add `services.web.functions["app/api/queues/read-garment/route.ts"]` with trigger `queue/v2beta`, topic `closet-read`, `retryAfterSeconds` 15, `maxDeliveries` 100. Add `/api/queues/` to the public paths, since Clerk must not turn deliveries away. If Task 1 found that a public POST can reach the route, stop and report instead.
- [ ] **Step 6: Run** `pnpm test && pnpm lint && pnpm build`. Expected: pass. **Step 7: Commit** `feat(web): closet routes, upload links and reading queue`.

---

### Task 14: Wizard state

**Files:** Create `apps/web/lib/add-clothes-controller.ts`, `lib/use-add-clothes.ts`, `tests/add-clothes-controller.test.ts`.

**Produces:**

```ts
export type Step = "upload" | "worn" | "fits" | "pictures" | "check" | "done"
export type Item = { id: string | null; file: File | null; preview: string | null; upload: "waiting" | "sending" | "sent" | "failed"; error: string | null }
export type WizardState = { step: Step; direction: 1 | -1; items: Item[]; worn: ReadonlySet<string>; poorFit: ReadonlySet<string>; closet: ClosetView; busy: boolean; error: string | null; confirmNoneWorn: boolean }
export class AddClothesController { subscribe; dispose; add(files: File[]); retry(index); removeItem(index); toggleWorn(id); allNew(); togglePoorFit(id); choosePictures(keep); next(); back(); fix(id, change); retake(id, file, isPrint) }
export function firstUnfinishedStep(closet: ClosetView): Step
```

- [ ] **Step 1: Failing tests**, with fake dependencies and timers:

```ts
it("reserves, uploads four at a time, then queues the sent ones")
it("one failed upload leaves the others going and offers retry")       // 24 files, number 7 fails twice then works
it("next is possible once every photo is sent or removed")
it("removing a failed photo deletes its reservation")
it("refuses a 41st photo, a non-image and a file over 10 MB with the spec's words")
it("continuing with nothing worn asks first")
it("allNew marks every new garment worn")
it("untouched garments are saved as a good fit")
it("asks only about garments without answers")                          // existing garments never appear
it("skips Pictures once it was answered")
it("polls the closet every 5 seconds on Check while something is queued, and stops after dispose")
it("resumes at the first step with missing answers")
it("daily limit shows: That's enough for today. Your closet is saved.")
```

- [ ] **Step 2: Run.** Expected: fail. **Step 3: Implement** in the style of `StyleQuizController`: React-free, everything settling after `dispose` ignored. Uploads use `uploadPresigned` with `handleUploadUrl: "/api/closet/upload"`. Release object URLs on removal and dispose.
- [ ] **Step 4: Run.** Expected: pass. **Step 5: Commit** `feat(web): add clothes wizard state`.

---

### Task 15: Wizard screens

**Files:** Create `apps/web/app/closet/add/page.tsx`, `components/closet/{add-clothes-flow,upload-step,garment-grid,pictures-step,check-step,garment-editor,garment-picture}.tsx`, `tests/add-clothes-flow.test.ts`.

**Consumes:** Task 14; `Tile`, `Button`, `ConfirmDialog`, `Modal`, `lib/motion.ts`, and the header and progress layout of `StyleQuizFlow`.

`/closet/add?from=cleanup|closet` returns to `/closet/cleanup` or `/closet`; any other value means `/closet`. The page answers 404 while the feature is off for the person.

- [ ] **Step 1: Failing render tests:**

```ts
it("shows the intro only for an empty closet")   // "We keep a written description of each garment. We delete your photos unless you ask us to keep them."
it("recommends laying clothes flat, on the upload step")   // "Lay each garment flat on a plain surface of a different colour. Flat works better than a hanger."
it("says to keep the app open while sending, then: All uploaded. You can close this, and we'll have your closet ready shortly.")
it("worn grid: Tap everything you still wear. with a These are new button")
it("fits grid: Tap anything that doesn't fit well.")
it("tiles are toggle buttons with aria-pressed and a name such as Photo 3")
it("a photo that cannot be previewed shows a numbered card that can still be tapped")
it("pictures step: both buttons have the same variant and none is preselected; Skip saves no")
it("check step shows Working on it, the retake reason, It's a print, What is this? and Try again")
it("an unknown ?from goes to /closet")   // including //evil.example
```

- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.** Retake copy comes from the spec's error table. `GarmentPicture` shows the cutout, or else an outline icon for the garment's family tinted with its main colour. Tap targets are at least 44 px; focus moves to each step's heading; motion respects reduced motion through the existing provider.
- [ ] **Step 4: Run** the tests, then walk the wizard once at 390 px and 1280 px in a browser against the local API. Expected: no horizontal scroll, and it works by keyboard alone.
- [ ] **Step 5: Commit** `feat(web): add clothes wizard`.

---

### Task 16: Reveal, My closet and navigation

**Files:** Create `apps/web/app/closet/page.tsx`, `app/closet/cleanup/page.tsx`, `components/closet/{reveal,closet-page,garment-card,gap-list}.tsx`, `lib/closet-server.ts`, `tests/closet-pages.test.ts`. Modify `lib/nav.ts`, `components/dashboard-shell.tsx`, the pages that render the shell, `tests/dashboard-shell.test.ts`.

**Produces:** `currentClosetStatus(): Promise<ClosetStatus>` (`{enabled: false, to_check: 0}` on any failure); `NavKey` gains `"closet"`; `DashboardShell` gains `closet?: ClosetStatus`.

- [ ] **Step 1: Failing tests:**

```ts
it("groups by verdict in the order Go, Upgrade, Adjust or combine, Stay, with counts")
it("each garment shows its reason, its tip and Keep anyway; a kept one offers Undo")
it("unanswered garments sit under Two quick questions")
it("shows three gaps, then See all")
it("I don't need this hides a role, and My closet can bring it back")
it("cleanup with an empty closet redirects to the wizard; with unanswered garments too")
it("cleanup with answers offers Add clothes and Answer the questions again")
it("My closet offers edit, answer again, delete with a confirmation, and turning pictures off with a confirmation")
it("no Closet entry when off; an entry when on; a mark with an accessible label when to_check > 0")
it("a closet that cannot be loaded shows an error with a retry, not an empty closet")
```

- [ ] **Step 2: Run.** Expected: fail. **Step 3: Implement.** Order the reveal as the spec's sketch does, with Go open first. Fetch the status in parallel with the profile so no page gets slower.
- [ ] **Step 4: Run** `pnpm test && pnpm lint && pnpm build`, then look at both pages at 390 px and 1280 px, light and dark. Expected: pass.
- [ ] **Step 5: Commit** `feat(web): closet cleanup and my closet`.

---

### Task 17: Prove it, then switch it on

**Files:** Create `scripts/evaluate_closet.py`, `scripts/closet_upload_attacks.py`, `docs/runbooks/closet-rollout.md`. Modify `api.just`.

- [ ] **Step 1: Evaluation.** `just api closet-eval --photos DIR --labels FILE` runs the real cutter and reader over the test set and prints each target beside its result: usable cutout 90%, family 90%, type 75%, main colour 85%, median under 6 seconds. It exits 1 on a miss. Photos and labels stay outside the repository.
- [ ] **Step 2: Tune if needed.** Only the constants in Tasks 3 and 4 and the prompt in Task 7 may change. If a target still fails, report it; do not lower the target.
- [ ] **Step 3: Attack script** against staging with two test accounts. Each must fail, and the script checks the other account's files afterwards: another path in a valid link; reuse after upload; use after it expires; an 11 MB file; a text file; a text file labelled `image/jpeg` (the upload may pass, but reading must answer `needs_retake`); the link used to read; the link used to delete.
- [ ] **Step 4: Full flow on staging.** 40 photos ready in under 5 minutes; close the tab after upload and come back; "forget me" halfway through, then confirm that no row and no file remains.
- [ ] **Step 5: Runbook.** The order: set `CLOSET_READ_SECRET` and the flags on staging, evaluation, attacks, full flow; then production with only the owner's account; then everyone. Each production step needs the owner's yes. Switching off is `COOLHUNTER_CLOSET_ENABLED=false` with an empty account list; data stays until purged or forgotten.
- [ ] **Step 6: Commit** `test: closet evaluation and upload attack checks`.
- [ ] **Step 7: Report** the results as they are, including anything not run, and ask before production.
