"use client";

import { UserButton } from "@clerk/nextjs";
import { useRouter } from "next/navigation";
import { type ReactNode, useId } from "react";
import { DashboardShell } from "@/components/dashboard-shell";
import { FragranceCredit } from "@/components/fragrance-quiz/favorite-search";
import { PerfumeIcon } from "@/components/fragrance-quiz/fragrance-icons";
import { flagUrl } from "@/lib/countries";
import { incompleteFor } from "@/lib/dashboard";
import { profileProgress } from "@/lib/profile-progress";
import type { ProfileView } from "@/lib/profile";
import type { ProfileController, ProfileState } from "@/lib/profile-controller";
import {
  fragranceLabels,
  genderLabel,
  locationSummary,
  sizesSummary,
  styleLabels,
  styleSummary,
} from "@/lib/profile-summary";
import { useProfile } from "@/lib/use-profile";
import { CountryCurrency } from "./country-currency";
import { DangerZone } from "./danger-zone";
import { FragranceRowActions } from "./fragrance-row-actions";
import { GenderCards } from "./gender-cards";
import { CoatHanger, Globe, Palette, Pants, UserCircle } from "./icons";
import { ProfileProgressStrip } from "./profile-progress";
import { ProfileRow } from "./profile-row";
import { StatedScents } from "./stated-scents";
import { RedoStudyAction } from "./redo-study-dialog";
import { SizeCards } from "./size-cards";
import { Swatches } from "./study-result";
import { StyleRowActions } from "./style-row-actions";

type Actions = Pick<ProfileController, "pickGender" | "setSizes" | "setLocation">;

function LocationSummary({ country, currency }: ReturnType<typeof locationSummary> & object) {
  return (
    <span className="flex items-center gap-2">
      {country && (
        // eslint-disable-next-line @next/next/no-img-element -- a flag SVG shares a mask id, so it cannot be inlined or resized by next/image
        <img
          src={flagUrl(country.code)}
          alt=""
          width={20}
          height={20}
          className="size-5 shrink-0 rounded-full"
        />
      )}
      <span className="truncate">{[country?.name, currency].filter(Boolean).join(" · ")}</span>
    </span>
  );
}

/** A section label inside a row, one level under the row's own heading. */
function StyleLabel({ id, children }: { id: string; children: ReactNode }) {
  return (
    <h3
      id={id}
      className="text-xs font-semibold tracking-wide text-neutral-600 uppercase dark:text-neutral-400"
    >
      {children}
    </h3>
  );
}

/** A labelled group of small tags; nothing when empty. */
function StyleTags({ label, tags }: { label: string; tags: string[] }) {
  const labelId = useId();
  if (tags.length === 0) return null;
  return (
    <div className="flex flex-col gap-1.5">
      <StyleLabel id={labelId}>{label}</StyleLabel>
      <ul aria-labelledby={labelId} className="flex flex-wrap gap-2">
        {tags.map((tag) => (
          <li
            key={tag}
            className="rounded-full border border-neutral-400 px-2.5 py-0.5 text-xs text-neutral-800 dark:border-neutral-500 dark:text-neutral-200"
          >
            {tag}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The grouped list of rows. The colour row's action and the footer (the danger zone) come in as slots. */
export function ProfileBody({
  state,
  actions,
  colourAction,
  styleActions,
  fragranceActions,
  footer,
  refresh,
}: {
  state: ProfileState;
  actions: Actions;
  colourAction: ReactNode;
  /** The My Style row's actions (retake and clear). */
  styleActions: ReactNode;
  fragranceActions: ReactNode;
  footer: ReactNode;
  refresh(): Promise<void>;
}) {
  const { profile, sizes, error } = state;
  const gender = genderLabel(profile.gender);
  const sizeLine = sizesSummary(sizes);
  const place = locationSummary(profile.country, profile.currency);
  const styleLine = styleSummary(profile.personal_style);
  const style = profile.personal_style ? styleLabels(profile.personal_style) : null;
  const fragrance = profile.fragrance ? fragranceLabels(profile.fragrance) : null;
  const progress = profileProgress({
    gender: gender !== null,
    sizes: sizeLine !== null,
    colour: profile.colour !== null,
    style: profile.personal_style !== null,
    fragrance: profile.fragrance !== null,
    location: place !== null,
  });
  return (
    <div className="flex flex-col gap-6">
      {error && (
        <p
          role="alert"
          className="rounded-lg border border-red-800 bg-red-50 px-3 py-2 text-sm text-red-900 dark:border-red-400 dark:bg-red-950 dark:text-red-200"
        >
          {error}
        </p>
      )}
      <ProfileProgressStrip progress={progress} />
      <div className="overflow-hidden rounded-2xl border border-neutral-300 bg-white dark:border-neutral-700 dark:bg-neutral-950">
        <ProfileRow
          title="Gender"
          anchor="profile-gender"
          Icon={UserCircle}
          summary={gender}
          empty={gender === null}
        >
          <GenderCards value={profile.gender} onChange={actions.pickGender} />
        </ProfileRow>
        <ProfileRow
          title="Sizes"
          anchor="profile-sizes"
          Icon={Pants}
          summary={<span className="truncate">{sizeLine}</span>}
          empty={sizeLine === null}
        >
          <SizeCards gender={profile.gender} value={sizes} onChange={actions.setSizes} />
        </ProfileRow>
        <ProfileRow
          title="Colour palette"
          anchor="profile-colour"
          todo={profile.colour === null ? "One selfie, deleted right after" : undefined}
          Icon={Palette}
          summary={profile.colour?.season}
          empty={profile.colour === null}
        >
          <div className="flex flex-col gap-4">
            {profile.colour ? (
              <>
                <p className="text-lg font-semibold">{profile.colour.season}</p>
                <Swatches label="Your colours" names={profile.colour.palette} align="start" />
                <Swatches label="Your neutrals" names={profile.colour.neutrals} align="start" />
              </>
            ) : (
              <p className="text-sm text-neutral-600 italic dark:text-neutral-400">None</p>
            )}
            <div>{colourAction}</div>
          </div>
        </ProfileRow>
        <ProfileRow
          title="My Style"
          anchor="profile-style"
          todo={profile.personal_style === null ? "A short quiz" : undefined}
          Icon={CoatHanger}
          summary={<span className="truncate">{styleLine}</span>}
          empty={styleLine === null}
        >
          <div className="flex flex-col gap-4">
            {style && (
              <>
                <div className="flex flex-col gap-1">
                  <StyleLabel id="style-primary-label">Your style</StyleLabel>
                  <p className="text-lg font-semibold">{styleLine}</p>
                  <ul
                    aria-labelledby="style-primary-label"
                    className="flex flex-col gap-0.5 text-sm text-neutral-700 dark:text-neutral-300"
                  >
                    {style.primary.map((p) => (
                      <li key={p.name}>
                        <b className="font-semibold">{p.name}</b>: {p.blurb}
                      </li>
                    ))}
                  </ul>
                </div>
                <StyleTags label="Also leaning toward" tags={style.secondary} />
                <StyleTags label="You like" tags={style.liked} />
                <StyleTags label="You avoid" tags={style.avoided} />
              </>
            )}
            <div>{styleActions}</div>
          </div>
        </ProfileRow>
        <ProfileRow
          title="My Fragrance"
          anchor="profile-fragrance"
          todo={profile.fragrance === null ? "A short quiz" : undefined}
          Icon={PerfumeIcon}
          summary={
            <span className="truncate">{fragrance ? fragrance.title : "Still exploring"}</span>
          }
          empty={fragrance === null && profile.scents === null}
        >
          <div className="flex flex-col gap-4">
            {fragrance ? (
              <>
                <p className="text-lg font-semibold">{fragrance.title}</p>
                {fragrance.projection && (
                  <p className="text-sm text-neutral-700 dark:text-neutral-300">
                    Preferred presence: {fragrance.projection}
                  </p>
                )}
                {fragrance.title !== "Fragrance-free" && (
                  <>
                    <StyleTags label="Scents you like" tags={fragrance.notes} />
                    <StyleTags label="Occasions" tags={fragrance.occasions} />
                    <StyleTags label="Scents you avoid" tags={fragrance.avoids} />
                    {fragrance.favourites.length > 0 && (
                      <div className="space-y-1">
                        <h3 className="text-xs font-semibold tracking-wide text-neutral-600 uppercase dark:text-neutral-400">
                          Fragrances you enjoy
                        </h3>
                        <ul className="space-y-1 text-sm">
                          {fragrance.favourites.map((f) => (
                            <li key={f.provider_id ?? f.label}>
                              {f.label}
                              {!f.provider_id && " (unverified name)"}
                            </li>
                          ))}
                        </ul>
                        {fragrance.favourites.some((f) => f.provider_id) && <FragranceCredit />}
                      </div>
                    )}
                  </>
                )}
              </>
            ) : profile.scents ? (
              <StatedScents scents={profile.scents} refresh={refresh} />
            ) : (
              <p className="text-sm text-neutral-600 dark:text-neutral-400">
                Discover the scent families and notes you gravitate towards.
              </p>
            )}
            <div>{fragranceActions}</div>
          </div>
        </ProfileRow>
        <ProfileRow
          title="Country and currency"
          anchor="profile-location"
          Icon={Globe}
          summary={place && <LocationSummary {...place} />}
          empty={place === null}
        >
          <CountryCurrency
            country={profile.country}
            currency={profile.currency}
            onChange={actions.setLocation}
          />
        </ProfileRow>
      </div>
      {footer}
    </div>
  );
}

/** My Profile inside the dashboard: what the shopper knows, editable here or in the chat. */
export function ProfilePage({ initial }: { initial: ProfileView }) {
  const { state, actions, refresh } = useProfile(initial);
  const router = useRouter();
  return (
    <DashboardShell active="profile" incomplete={incompleteFor(state.profile)}>
      <main className="h-full overflow-y-auto">
        <header className="flex items-center justify-between border-b border-neutral-200 px-4 py-2 dark:border-neutral-800">
          <h1 className="text-lg font-semibold">My Profile</h1>
          <UserButton />
        </header>
        <div className="mx-auto flex max-w-3xl flex-col gap-4 px-4 py-6">
          <p className="text-sm text-neutral-700 dark:text-neutral-300">
            What the shopper knows about you. Change anything here, or just tell the shopper in the
            chat.
          </p>
          <ProfileBody
            state={state}
            actions={actions}
            colourAction={<RedoStudyAction saved={state.profile.colour} refresh={refresh} />}
            styleActions={
              <StyleRowActions
                hasResult={state.profile.personal_style !== null}
                refresh={refresh}
              />
            }
            fragranceActions={
              <FragranceRowActions
                hasResult={state.profile.fragrance !== null || state.profile.scents !== null}
                hasQuiz={state.profile.fragrance !== null}
                refresh={refresh}
              />
            }
            refresh={refresh}
            footer={<DangerZone onForget={() => router.replace("/onboarding")} />}
          />
        </div>
      </main>
    </DashboardShell>
  );
}
