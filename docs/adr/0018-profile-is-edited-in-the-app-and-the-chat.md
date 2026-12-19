# The profile is edited in the app and in the chat, the colour readout stays on the server, and gender filters while palettes only rank

The shopper's profile now has two editors on one store. The chat keeps its agents (the stylist and the colorist), which read what the user says. The web app adds onboarding and a My Profile page, which edit the same profile through `/v1/profile` (`entrypoints/profile_api.py`), with matching proxy routes under `/api/profile` that forward the Clerk token. A change made in one place shows in the other, because both write the profile in Postgres under the same user key.

**Why two editors.** A picker is faster and exact where a sentence is slow and open to misreading, and the chat is still the quickest way to say "I'm a 42 in trousers". The app's `ColourStudyActions` shares `read_selfie`, `season_from` and the same study record with the chat's colour-study flow, and the app uses the same `ForgetMe`, so the two paths cannot drift apart on what a study or a deletion does. The calls need no model, so a tap is fast and costs nothing.

**The readout stays on the server.** The study keeps its measured numbers and answers in its own short-lived record, apart from the profile, as before ([ADR 0008](0008-selfie-passes-through-private-blob.md)). The browser gets the readout to draw and keeps only the screen it is on. Only "Yes, that's me" (`POST /v1/profile/colour-study/confirm`) writes the season to the profile; closing the dialog, retaking the selfie or changing the answers leaves the saved season as it was. The selfie goes to the private Blob and is deleted after each attempt, and no model sees it.

**Gender filters; palettes only rank.** The gender fact (female, male, non-binary) filters a catalog search to the Female or Male department. Non-binary, or no gender saved, applies no filter, and a gender stated in the message overrides the profile's for that search. The season's palette and its five neutrals only rank results and never hide one. The two rules are kept apart on purpose: a filter can leave a user with fewer results, so it applies only where the user said it should, and a gender is saved only from the user's own first-person statement. The model-led tool `save_profile_fact` has no code check for that last rule and relies on its docstring.

**Onboarding is recorded, not derived.** A user's first visit records `joined_at`, and leaving onboarding records `completed` or `skipped` with a time, the first record winning. Neither is a fact, and neither counts toward whether the profile is empty. Which steps are missing is always worked out from the facts, so a fact added in the chat clears the dot on My Profile. Forget-me deletes the profile row and so also clears both records, and onboarding starts again.

**Considered and turned down** (from the design spec):

- **The app drives the chat agents with hidden messages.** No new API, but every tap becomes a model call: slow, costly and unable to return an exact validated answer for a picker.
- **The app writes facts only and the colour study stays in the chat.** The least work, but the palette and neutrals could not come back to the screen, which was a requirement.

**Costs.** A second write path to keep consistent with the chat, a new API surface to secure and test, and a gender filter that can narrow a search. Known gaps: the conversation list is on `/chat` only, and a user who leaves onboarding after saving a fact is not sent back to it, because the profile is no longer empty.
