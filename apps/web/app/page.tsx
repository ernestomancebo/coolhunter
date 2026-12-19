import { auth } from "@clerk/nextjs/server";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { HeroCarousel } from "@/components/landing/hero-carousel";
import { SiteFooter } from "@/components/landing/site-footer";
import { LANDING_IMAGES } from "@/lib/landing-images";

export const metadata: Metadata = {
  title: "Coolhunter: your personal shopper and stylist",
  description:
    "Coolhunter remembers your sizes, budget and colours, and finds clothes that match you. Join the waitlist.",
  robots: { index: true, follow: true },
  openGraph: {
    title: "Coolhunter: your personal shopper and stylist",
    description: "Get results that match you, always.",
    url: "https://www.coolhunter.app",
    siteName: "Coolhunter",
    type: "website",
    images: LANDING_IMAGES.slice(0, 1).map((image) => ({
      url: `https://www.coolhunter.app${image.src}`,
    })),
  },
};

const EXPECT = [
  {
    title: "It remembers you",
    body: "Your sizes, measurements, budget and whether you want the exact item or the same style. Tell it once; change it any time.",
  },
  {
    title: "Your colours, from one selfie",
    body: "A short colour study finds your season and the colours that suit you. The selfie is measured on our server and deleted at once.",
  },
  {
    title: "Clothes that match you",
    body: "Ask for a garment in your own words and get pieces in your size, within your budget, in your colours. Coming soon.",
  },
];

/** The public landing page; a signed-in visitor goes straight to the chat. */
export default async function Landing() {
  const { userId } = await auth();
  if (userId) redirect("/chat");

  return (
    <>
      <section className="relative isolate flex min-h-dvh flex-col justify-end px-6 pt-24 pb-20 text-white sm:justify-center sm:pb-24 lg:bg-neutral-950 lg:px-0">
        <HeroCarousel />
        {/* from lg the photo takes the right 58%, so the text never covers a face */}
        <div className="mx-auto w-full max-w-5xl lg:mx-0 lg:w-[42%] lg:max-w-none lg:px-12 xl:px-16">
          <p className="mb-4 text-sm font-medium tracking-[0.2em] uppercase text-white/80">
            Coolhunter
          </p>
          <h1 className="max-w-3xl text-4xl leading-tight font-semibold text-balance sm:text-6xl lg:text-5xl xl:text-6xl">
            Coolhunter, your personal shopper and stylist.
          </h1>
          <p className="mt-5 max-w-xl text-lg text-white/90 sm:text-xl">
            Get results that match you, always.
          </p>
          <div className="mt-10 flex flex-wrap items-center gap-6">
            <Link
              href="/waitlist"
              className="rounded-full bg-white px-7 py-3 text-base font-semibold text-neutral-900 shadow-sm transition hover:bg-neutral-200 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-white"
            >
              Join the waitlist
            </Link>
            <Link
              href="/sign-in"
              className="text-sm text-white/90 underline-offset-4 hover:underline"
            >
              Already in? Sign in
            </Link>
          </div>
        </div>
      </section>

      <main>
        <section aria-labelledby="expect" className="px-6 py-20">
          <div className="mx-auto max-w-5xl">
            <h2 id="expect" className="text-2xl font-semibold sm:text-3xl">
              What to expect
            </h2>
            <ul className="mt-10 grid gap-10 sm:grid-cols-3">
              {EXPECT.map((item) => (
                <li key={item.title}>
                  <h3 className="font-semibold">{item.title}</h3>
                  <p className="mt-2 text-neutral-600 dark:text-neutral-400">{item.body}</p>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section
          aria-labelledby="privacy"
          className="bg-neutral-100 px-6 py-20 dark:bg-neutral-900"
        >
          <div className="mx-auto max-w-3xl">
            <h2 id="privacy" className="text-2xl font-semibold sm:text-3xl">
              Your data stays yours
            </h2>
            <ul className="mt-8 space-y-4 text-neutral-700 dark:text-neutral-300">
              <li>
                <strong>We never train AI on your data,</strong> and we never sell it.
              </li>
              <li>
                <strong>Your colour study runs on our own server</strong> with computer vision. Your
                selfie is never sent to any AI model, and it is deleted the moment it is measured.
              </li>
              <li>
                <strong>Your chat is answered by AI models whose providers keep nothing</strong>{" "}
                (zero data retention), and they see your profile only under an anonymous key, never
                your name or email.
              </li>
              <li>
                <strong>Say &ldquo;forget me&rdquo;</strong> and we delete your profile, colour
                study, chats and photos.
              </li>
            </ul>
            <p className="mt-8">
              <Link href="/privacy" className="font-medium underline underline-offset-4">
                Read the full privacy notice
              </Link>
            </p>
          </div>
        </section>
      </main>

      <SiteFooter />
    </>
  );
}
