"use client";

import { UserButton } from "@clerk/nextjs";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { DashboardShell } from "@/components/dashboard-shell";
import { incompleteFor } from "@/lib/dashboard";
import type { ProfileView } from "@/lib/profile";
import type { ProfileController, ProfileState } from "@/lib/profile-controller";
import { flagUrl } from "@/lib/countries";
import { genderLabel, locationSummary, sizesSummary } from "@/lib/profile-summary";
import { useProfile } from "@/lib/use-profile";
import { CountryCurrency } from "./country-currency";
import { DangerZone } from "./danger-zone";
import { GenderCards } from "./gender-cards";
import { Globe, Palette, Pants, UserCircle } from "./icons";
import { ProfileRow } from "./profile-row";
import { RedoStudyAction } from "./redo-study-dialog";
import { SizeCards } from "./size-cards";
import { Swatches } from "./study-result";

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

/** The grouped list of rows. The colour row's action and the footer (the danger zone) come in as slots. */
export function ProfileBody({
  state,
  actions,
  colourAction,
  footer,
}: {
  state: ProfileState;
  actions: Actions;
  colourAction: ReactNode;
  footer: ReactNode;
}) {
  const { profile, sizes, error } = state;
  const gender = genderLabel(profile.gender);
  const sizeLine = sizesSummary(sizes);
  const place = locationSummary(profile.country, profile.currency);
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
      <div className="overflow-hidden rounded-2xl border border-neutral-300 bg-white dark:border-neutral-700 dark:bg-neutral-950">
        <ProfileRow title="Gender" Icon={UserCircle} summary={gender} empty={gender === null}>
          <GenderCards value={profile.gender} onChange={actions.pickGender} />
        </ProfileRow>
        <ProfileRow
          title="Sizes"
          Icon={Pants}
          summary={<span className="truncate">{sizeLine}</span>}
          empty={sizeLine === null}
        >
          <SizeCards gender={profile.gender} value={sizes} onChange={actions.setSizes} />
        </ProfileRow>
        <ProfileRow
          title="Colour palette"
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
          title="Country and currency"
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
            footer={<DangerZone onForget={() => router.replace("/onboarding")} />}
          />
        </div>
      </main>
    </DashboardShell>
  );
}
