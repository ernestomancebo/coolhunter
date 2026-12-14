/**
 * The landing page's background photos: licensed stock (Unsplash or Pexels
 * licence: commercial use allowed), credited on /privacy. Files live in
 * public/landing/. `position` is the CSS object-position that keeps the
 * person in frame on narrow screens.
 */
export type LandingImage = {
  src: string;
  photographer: string;
  source: string;
  licence: "Unsplash License" | "Unsplash License & Public Domain" | "Pexels License";
  position: string;
};

export const LANDING_IMAGES: readonly LandingImage[] = [
  {
    src: "/landing/a.webp",
    photographer: "bmx22c",
    source: "https://unsplash.com/photos/VZdnHy9XpJ4",
    licence: "Unsplash License",
    position: "49% 50%",
  },
  {
    src: "/landing/u.webp",
    photographer: "Eden",
    source: "https://unsplash.com/photos/0wC0Q2V7Mfs",
    licence: "Unsplash License",
    position: "35% 40%",
  },
  {
    src: "/landing/m.webp",
    photographer: "Mohamad Khosravi",
    source: "https://unsplash.com/photos/zZxQm6td7CY",
    licence: "Unsplash License",
    position: "35% 8%",
  },
  {
    src: "/landing/g.webp",
    photographer: "Triangle Eight",
    source: "https://unsplash.com/photos/e7p013moYNk",
    licence: "Unsplash License",
    position: "39% 16%",
  },
  {
    src: "/landing/x.webp",
    photographer: "Cord Allman",
    source: "https://unsplash.com/photos/CYt2aqzHue0",
    licence: "Unsplash License",
    position: "49% 55%",
  },
  {
    src: "/landing/v.webp",
    photographer: "Luiz Rogério Nunes",
    source: "https://unsplash.com/photos/rbIKIPhpgDg",
    licence: "Unsplash License",
    position: "52% 50%",
  },
  {
    src: "/landing/j.webp",
    photographer: "pedram sedghi",
    source: "https://unsplash.com/photos/PWTczrUj8p8",
    licence: "Unsplash License",
    position: "75% 10%",
  },
  {
    src: "/landing/y.webp",
    photographer: "Camilla Carvalho",
    source: "https://unsplash.com/photos/0Ek6kBewgs4",
    licence: "Unsplash License",
    position: "33% 60%",
  },
  {
    src: "/landing/e.webp",
    photographer: "Aysegul Aytören",
    source: "https://unsplash.com/photos/7vL35ZmFkYc",
    licence: "Unsplash License",
    position: "56% 40%",
  },
  {
    src: "/landing/i.webp",
    photographer: "Reza Shahriari",
    source: "https://unsplash.com/photos/aFpKLim_6G8",
    licence: "Unsplash License",
    position: "47% 5%",
  },
  {
    src: "/landing/w.webp",
    photographer: "Daniil Onischenko",
    source: "https://unsplash.com/photos/rWlantJkWeA",
    licence: "Unsplash License",
    position: "55% 40%",
  },
  {
    src: "/landing/l.webp",
    photographer: "Dion Martins",
    source: "https://unsplash.com/photos/G9BtTVeG8WA",
    licence: "Unsplash License",
    position: "48% 50%",
  },
  {
    src: "/landing/q.webp",
    photographer: "Maria Armario Lorenzo",
    source: "https://unsplash.com/photos/Oe_qsIwwoSY",
    licence: "Unsplash License",
    position: "40% 24%",
  },
  {
    src: "/landing/aa.webp",
    photographer: "Brooke Cagle",
    source: "https://unsplash.com/photos/IbDLM07bLlg",
    licence: "Unsplash License",
    position: "51% 70%",
  },
  {
    src: "/landing/s.webp",
    photographer: "Sirio",
    source: "https://unsplash.com/photos/7_ZNLVlJchs",
    licence: "Unsplash License",
    position: "50% 24%",
  },
  {
    src: "/landing/c.webp",
    photographer: "Sou Jest",
    source: "https://unsplash.com/photos/j-rie7h5D6E",
    licence: "Unsplash License",
    position: "40% 10%",
  },
  {
    src: "/landing/t.webp",
    photographer: "César O'neill",
    source: "https://unsplash.com/photos/R9vVhZmZsLE",
    licence: "Unsplash License",
    position: "53% 50%",
  },
  {
    src: "/landing/z.webp",
    photographer: "Marek Mucha",
    source: "https://unsplash.com/photos/A1wX1WefmL0",
    licence: "Unsplash License",
    position: "48% 45%",
  },
  {
    src: "/landing/p.webp",
    photographer: "Caden Norcott",
    source: "https://unsplash.com/photos/O37tpakpOFY",
    licence: "Unsplash License",
    position: "57% 50%",
  },
  {
    src: "/landing/ab.webp",
    photographer: "Dmitry Vechorko",
    source: "https://unsplash.com/photos/BzBAumjvTVY",
    licence: "Unsplash License",
    position: "60% 50%",
  },
  {
    src: "/landing/r.webp",
    photographer: "atelierbyvineeth",
    source: "https://unsplash.com/photos/_hDg1Vjx2GM",
    licence: "Unsplash License",
    position: "66% 50%",
  },
  {
    src: "/landing/ac.webp",
    photographer: "Babak Eshaghian",
    source: "https://unsplash.com/photos/R0g9Ir6fA8U",
    licence: "Unsplash License",
    position: "42% 50%",
  },
];

/** Shown only if LANDING_IMAGES is empty: soft gradients in the page's palette. */
export const PLACEHOLDER_GRADIENTS: readonly string[] = [
  "linear-gradient(135deg, #3b2f2f 0%, #8c6e5d 50%, #d9c3a5 100%)",
  "linear-gradient(135deg, #1f2a36 0%, #4b5d6b 50%, #b8a99a 100%)",
  "linear-gradient(135deg, #2e2a24 0%, #6b5b4b 50%, #c9b79c 100%)",
];
