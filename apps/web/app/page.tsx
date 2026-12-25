import { auth } from "@clerk/nextjs/server";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { ChatDemo } from "@/components/landing/chat-demo";
import { HeroCarousel } from "@/components/landing/hero-carousel";
import { ProfilePreview } from "@/components/landing/profile-preview";
import { TasteTest } from "@/components/landing/taste-test";
import { buttonClass } from "@/components/ui/button";
import { SiteFooter } from "@/components/landing/site-footer";
import { NEXT, PROFILE_PART_LABELS, TODAY } from "@/lib/landing-copy";
import { LANDING_IMAGES } from "@/lib/landing-images";

export const metadata: Metadata = {
  title: "Coolhunter: your personal shopper and stylist",
  description:
    "Coolhunter remembers your sizes, colours and taste, then searches shops that deliver to you and says why each piece fits. Join the waitlist.",
  robots: { index: true, follow: true },
  openGraph: {
    title: "Coolhunter: your personal shopper and stylist",
    description: "Tell it once. Shop like it knows you.",
    url: "https://www.coolhunter.app",
    siteName: "Coolhunter",
    type: "website",
    images: LANDING_IMAGES.slice(0, 1).map((image) => ({
      url: `https://www.coolhunter.app${image.src}`,
    })),
  },
};

/** The public landing page; a signed-in visitor goes straight to the chat. */
export default async function Landing() {
  const { userId } = await auth();
  if (userId) redirect("/chat");

  return (
    <>
      <section className="relative isolate flex min-h-dvh flex-col justify-end px-6 pt-24 pb-20 text-white sm:justify-center sm:pb-24 lg:bg-black lg:px-0">
        <HeroCarousel />
        {/* from lg the photo takes the right 58%, so the text never covers a face */}
        <div className="mx-auto w-full max-w-5xl lg:mx-0 lg:w-[42%] lg:max-w-none lg:px-12 xl:px-16">
          <p className="mb-4 text-sm font-medium tracking-[0.2em] text-white/80 uppercase">
            Coolhunter
          </p>
          <h1 className="max-w-3xl text-[40px] leading-tight font-semibold text-balance">
            Tell it once. Shop like it knows you.
          </h1>
          <p className="mt-4 max-w-xl text-base text-white/90">
            Coolhunter remembers your sizes, colours and taste, then searches shops that deliver to
            you and says why each piece fits.
          </p>
          <div className="mt-8 flex flex-wrap items-center gap-4">
            <Link
              href="/waitlist"
              className={`${buttonClass("primary")} bg-white! text-neutral-900! focus-visible:outline-white!`}
            >
              Join the waitlist
            </Link>
            <Link
              href="/sign-in"
              className={`${buttonClass("quiet")} text-white! hover:bg-white/10!`}
            >
              Already in? Sign in
            </Link>
          </div>
        </div>
      </section>

      <main>
        <section aria-labelledby="ask" className="px-6 py-16">
          <div className="mx-auto max-w-5xl">
            <h2 id="ask" className="text-[28px] leading-tight font-semibold">
              Ask it in your own words
            </h2>
            <p className="mt-3 max-w-[60ch] text-base text-muted">
              No filters and no forms. Pick an example to see how it answers, and why each piece
              fits.
            </p>
            <div className="mt-8">
              <ChatDemo />
            </div>
          </div>
        </section>

        <section
          id="learns"
          aria-labelledby="learns-title"
          className="scroll-mt-4 bg-raised px-6 py-16"
        >
          <div className="mx-auto max-w-5xl">
            <h2 id="learns-title" className="text-[28px] leading-tight font-semibold">
              Now it learns you
            </h2>
            <p className="mt-3 max-w-[60ch] text-base text-muted">
              Three taps. Nothing is saved until you join.
            </p>
            <div className="mt-8">
              <TasteTest />
            </div>
          </div>
        </section>

        <section aria-labelledby="knows" className="px-6 py-16">
          <div className="mx-auto max-w-5xl">
            <h2 id="knows" className="text-[28px] leading-tight font-semibold">
              See what it knows
            </h2>
            <p className="mt-3 max-w-[60ch] text-base text-muted">
              My Profile is where your shopper keeps what it knows about you. Change anything here,
              or just tell it in the chat.
            </p>
            <div className="mt-8 grid items-start gap-10 lg:grid-cols-[3fr_2fr]">
              <ProfilePreview />
              <ul className="flex flex-col gap-6">
                <li>
                  <h3 className="text-sm font-semibold text-warning">Six parts, all optional</h3>
                  <p className="mt-2 text-sm text-muted">
                    {PROFILE_PART_LABELS.join(", ")}. Skip any of them.
                  </p>
                </li>
                <li>
                  <h3 className="text-sm font-semibold text-warning">Quizzes, not forms</h3>
                  <p className="mt-2 text-sm text-muted">
                    Pick the photos you like for your style. Answer a few questions for your scents.
                    A selfie with a sheet of white paper finds your colours, and is deleted at once.
                  </p>
                </li>
                <li>
                  <h3 className="text-sm font-semibold text-warning">It is yours</h3>
                  <p className="mt-2 text-sm text-muted">
                    Change a fact any time, or say &ldquo;forget me&rdquo; and everything is
                    deleted.
                  </p>
                </li>
              </ul>
            </div>
          </div>
        </section>

        <section aria-labelledby="today" className="bg-raised px-6 py-16">
          <div className="mx-auto max-w-5xl">
            <h2 id="today" className="text-[28px] leading-tight font-semibold">
              Today, and what is next
            </h2>
            <div className="mt-8 grid gap-6 md:grid-cols-[2fr_1fr]">
              <div className="rounded-card border border-line bg-bg p-6">
                <h3 className="text-sm font-semibold text-match">Today</h3>
                <ul className="mt-3 list-disc space-y-2 pl-5 text-base">
                  {TODAY.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </div>
              <div className="rounded-card border border-line bg-bg p-6">
                <h3 className="text-sm font-semibold text-warning">Next</h3>
                <ul className="mt-3 list-disc space-y-2 pl-5 text-base">
                  {NEXT.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </section>

        <section aria-labelledby="privacy" className="px-6 py-16">
          <div className="mx-auto grid max-w-5xl items-center gap-10 md:grid-cols-2">
            <div>
              <h2 id="privacy" className="text-[28px] leading-tight font-semibold">
                Your data stays yours
              </h2>
              <ul className="mt-6 max-w-[65ch] space-y-4 text-base text-muted">
                <li>
                  <strong>We never train AI on your data,</strong> and we never sell it.
                </li>
                <li>
                  <strong>Your colour study runs on our own server</strong> with computer vision.
                  Your selfie is never sent to any AI model, and it is deleted the moment it is
                  measured.
                </li>
                <li>
                  <strong>Your chat is answered by AI models whose providers keep nothing</strong>{" "}
                  (zero data retention), and they see your profile only under an anonymous key,
                  never your name or email.
                </li>
                <li>
                  <strong>Say &ldquo;forget me&rdquo;</strong> and we delete your profile, colour
                  study, chats and photos.
                </li>
              </ul>
              <p className="mt-6">
                <Link href="/privacy" className="font-medium underline underline-offset-4">
                  Read the full privacy notice
                </Link>
              </p>
            </div>
            <div className="rounded-card border border-line bg-surface p-8 text-center">
              <p className="text-2xl leading-snug font-semibold text-balance">Get in early.</p>
              <Link href="/waitlist" className={`${buttonClass("primary")} mt-6`}>
                Join the waitlist
              </Link>
            </div>
          </div>
        </section>
      </main>

      <SiteFooter />
    </>
  );
}
