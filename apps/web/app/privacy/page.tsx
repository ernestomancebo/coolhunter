import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";
import { SiteFooter } from "@/components/landing/site-footer";
import { LANDING_IMAGES } from "@/lib/landing-images";

export const metadata: Metadata = {
  title: "Privacy · Coolhunter",
  description: "What Coolhunter keeps, what it never does with your data, and who processes it.",
  robots: { index: true, follow: true },
};

/** Named once so a change of cache provider is one edit. */
const CACHE_PROVIDER = "Upstash (Upstash, Inc.)";

const PROCESSORS = [
  ["Clerk", "Your account and the waitlist."],
  [
    "Vercel",
    "Hosting, private file storage for photos you send and closet pictures, and the AI Gateway that reaches the AI models.",
  ],
  ["Neon", "The database that holds your profile, chats and closet descriptions."],
  [
    "10ML Fragrance Index",
    "Fragrance search terms, scent and occasion tags and fragrance references for discovery. In the chat, the search terms taken from what you say (notes, occasion, season, audience and the words you describe it with), the notes you like or avoid, the names and houses of fragrances you mention or saved as favourites, and fragrance ids. No account or complete profile is sent. The notes and the link on a fragrance you open come from 10ML when you open it, are held for up to 5 minutes and are not kept in your chat. 10ML is credited wherever they appear.",
  ],
  [
    "Shopify",
    "When you search, your search words (for an open search, with up to two material, silhouette or style words you said you like or your style quiz found), the filters applied (size, budget, colours, men's, women's or unisex), the currency for prices and the country you ship to. Never your name, email or account.",
  ],
  [
    CACHE_PROVIDER,
    "Holds product details (title, price, image, seller, shop link) for 5 minutes to show product cards. Never your account or what you type. Runs in the US (Oregon).",
  ],
  [
    "Pydantic Logfire",
    "Operational traces: the route, method, status and timings of each request. Not your chat text, not your profile and not your photos.",
  ],
] as const;

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-12">
      <h2 className="text-xl font-semibold text-fg">{title}</h2>
      <div className="mt-4 space-y-4 text-base text-muted">{children}</div>
    </section>
  );
}

/** The privacy notice. Every line is checked against the code and the ADRs in docs/adr. */
export default function Privacy() {
  return (
    <>
      <main className="mx-auto max-w-[65ch] px-6 py-12">
        <p>
          <Link href="/" className="text-sm text-muted hover:underline">
            ← Coolhunter
          </Link>
        </p>
        <h1 className="mt-6 text-[28px] leading-tight font-semibold">Privacy</h1>
        <p className="mt-4 text-base text-muted">
          Coolhunter is a personal shopper you chat with. Here is what it keeps, what it never does,
          and who helps us run it.
        </p>

        <Section title="We never train on your data">
          <p>
            Nothing you tell Coolhunter, and no photo you send, is used to train AI models, ours or
            anyone else&rsquo;s. We do not sell your data.
          </p>
        </Section>

        <Section title="Your colour study stays on our server">
          <p>
            The colour study runs on our own server with computer vision. Your selfie is never sent
            to any AI model. It is measured, and then deleted the moment the measuring is done. We
            keep only the numbers and your answers, until you confirm your season or cancel.
          </p>
        </Section>

        <Section title="How your chat is answered">
          <p>
            Your messages are answered by AI models reached through Vercel&rsquo;s AI Gateway with
            zero data retention: the model providers keep nothing once they have answered. To
            answer, they see the conversation, the searches you asked Coolhunter to keep watching
            for, and your profile: gender, sizes, measurements, budget (or one still waiting for its
            currency), currency, the country you ship to, whether you want exact or style matches,
            when you joined, whether you finished or skipped the first-run setup, and when
            Coolhunter last asked for your country or whether to forget you.
          </p>
          <p>
            They also see a short style summary: your colour season, the colours, materials,
            silhouettes and aesthetics your style quiz found you like or avoid, and the quiz&rsquo;s
            main style types. They see the scents you told Coolhunter you like or avoid or, once you
            complete the fragrance quiz, the notes and occasions it found and whether you prefer
            fragrance-free. They never see your style or fragrance quiz answers or scores. While a
            clothing search is in progress they also see what you asked for and the one detail
            Coolhunter wants to ask you next.
          </p>
          <p>
            Requests to the models carry no account identifier: not your name, email or account id,
            and not the anonymous key your data is stored under.
          </p>
        </Section>

        <Section title="What we keep, and for how long">
          <ul className="list-disc space-y-2 pl-5">
            <li>
              Your profile: until you change or delete it. It holds your gender, sizes,
              measurements, budget, the country you ship to, the currency for prices, your colour
              season, the date you joined, and whether you finished or skipped the first-run setup,
              with the time.
            </li>
            <li>
              Your style quiz answers and the style results they produce: until you redo the quiz,
              clear the result or delete your profile.
            </li>
            <li>
              Your confirmed fragrance quiz answers and scent preferences: until you redo the quiz,
              clear them or delete your profile.
            </li>
            <li>
              Your chats, with the searches in them (product references, the words and filters
              searched with, the reasons each product matched, and the colour season, style likes
              and dislikes, and style quiz results each search was ranked by, so you can page
              through the results later) and the fragrances shown in them (for each, its name, house
              and concentration, why it was picked, where it clashes with scents you avoid or a
              fragrance-free preference, and which of your preferences the picks used, but never its
              list of notes or its link): deleted after 30 days without activity, with any photos in
              them. These search copies stay with the chat until it is deleted, even if you later
              redo or clear the style or fragrance quiz or your saved scents.
            </li>
            <li>A colour study you leave unfinished: deleted after 30 days.</li>
            <li>
              A clothing search in progress in a chat (what you asked for, its filters, the country
              it ships to, and the colour season and style likes and dislikes it was ranked by) and
              the question waiting for your answer: deleted after 30 days without a change, or
              sooner when you say &ldquo;forget me&rdquo;.
            </li>
            <li>
              Searches you ask Coolhunter to keep watching for, and its working notes on your
              conversation: until you say &ldquo;forget me&rdquo; or delete your profile.
            </li>
          </ul>
          <p>
            Everything is stored under an anonymous key, not your account id. The one exception is a
            selfie while it waits to be measured: its file path carries your account id, and it is
            deleted as soon as it is measured, or within a day if it never is.
          </p>
        </Section>

        <Section title="Your closet">
          <p>The closet is not open to everyone yet. This part applies only if you use it.</p>
          <p>
            We keep a written description of each garment: its type, colours, pattern, details and
            material, what you tell us about it (whether you still wear it and whether it fits, each
            with the date you answered, and whether to keep it anyway) and anything you correct. It
            stays until you delete the garment or say &ldquo;forget me&rdquo;. Your answer about
            pictures and your choice of which basics to look for stay until you say &ldquo;forget
            me&rdquo;.
          </p>
          <p>
            The photo you upload waits in private storage until our server has read it, and is then
            deleted. It is also deleted if we refuse it or give up reading it. While it waits, it is
            the file as your device sent it, including any location or camera details inside it. A
            photo still there is deleted by the first daily cleanup after it is a day old, so within
            about two days. If a deletion fails, a later cleanup tries again.
          </p>
          <p>
            Our server checks each photo for a face or bare skin and refuses one that shows a
            person. This is a strong filter, not a guarantee. If it misses someone, or you tell us a
            face is a print, a picture of a person can be stored and sent to the AI model in the
            cut-out. If you tell us that a refused face is a print on the garment, that check is
            skipped for the new photo and any later retake of that garment.
          </p>
          <p>
            To name a garment, our server cuts it out of the photo and sends that cut-out, on a
            plain grey background, to a hosted AI model through Vercel&rsquo;s AI Gateway with zero
            data retention. The photo itself is not sent, and the request carries no account
            identifier. The cut-out is what our software takes to be the garment, so it can include
            a hanger or a hand. Colours are measured on our own server, and the advice about your
            closet comes from fixed rules, not from a model.
          </p>
          <p>
            We also save a small picture of the cut-out, without the location or camera details of
            your photo. We keep these pictures for longer than about two days only if you agree. If
            you say no, saved pictures are deleted and no new ones are kept. If you have not
            answered, the first daily cleanup after a picture is a day old deletes it, so within
            about two days. If a cleanup fails, a later one tries again. If you say yes, a picture
            stays until you turn pictures off, delete the garment or say &ldquo;forget me&rdquo;.
          </p>
        </Section>

        <Section title="Deleting everything">
          <p>
            Say &ldquo;forget me&rdquo; in the chat. After you confirm, we delete your profile, your
            colour study, your chats, any search in progress and every photo you sent. You can do
            the same from My Profile with &ldquo;Forget my profile&rdquo;. Deleting your profile
            removes everything in it, including your style and fragrance quiz results, your join
            date, your setup record and your saved searches, so the first-run setup starts again the
            next time you visit. You can also delete one conversation, or ask Coolhunter to forget
            one detail.
          </p>
          <p>
            If you use the closet, &ldquo;forget me&rdquo; also deletes your garment descriptions,
            their pictures, any photo still waiting and your closet choices. Two things can outlast
            it for a short time. One is the count of closet photos you added that day, which we use
            for a daily limit: it is stored under your anonymous key, and a daily cleanup removes it
            after that day ends. The other is a photo or cut-out still being uploaded or read when
            you asked, which a daily cleanup removes, normally within about two days.
          </p>
        </Section>

        <Section title="Cookies">
          <p>
            Clerk sets the cookies that keep you signed in. We use no advertising or analytics
            cookies and no tracking scripts.
          </p>
        </Section>

        <Section title="Who processes data for us">
          <dl className="space-y-3">
            {PROCESSORS.map(([name, what]) => (
              <div key={name}>
                <dt className="font-medium text-fg">{name}</dt>
                <dd>{what}</dd>
              </div>
            ))}
          </dl>
        </Section>

        {LANDING_IMAGES.length > 0 && (
          <Section title="Photo credits">
            <ul className="space-y-1 text-xs text-muted">
              {LANDING_IMAGES.map((image) => (
                <li key={image.src}>
                  Photo by{" "}
                  <a
                    href={image.source}
                    className="underline underline-offset-4"
                    rel="noopener noreferrer"
                  >
                    {image.photographer}
                  </a>
                  , {image.licence}
                </li>
              ))}
            </ul>
          </Section>
        )}
      </main>
      <SiteFooter />
    </>
  );
}
