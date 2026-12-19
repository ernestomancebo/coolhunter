// Copies the circle-flags SVGs (MIT, https://github.com/HatScripts/circle-flags,
// the `circle-flags` devDependency) for the countries in lib/countries.ts into
// public/flags/{code}.svg, with its LICENSE.md, so the country picker never
// asks a third-party CDN for a flag. Run once after the country list or the
// package changes:
//   node scripts/make-flags.mjs
import { copyFileSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const web = join(dirname(fileURLToPath(import.meta.url)), "..");
const source = join(
  dirname(createRequire(import.meta.url).resolve("circle-flags/package.json")),
  "flags",
);
const target = join(web, "public", "flags");

const list = readFileSync(join(web, "lib", "countries.ts"), "utf8");
const block = list.slice(
  list.indexOf("export const COUNTRIES"),
  list.indexOf("export const CURRENCIES"),
);
const codes = [...block.matchAll(/code: "([A-Z]{2})"/g)].map((m) => m[1].toLowerCase());
if (codes.length === 0) throw new Error("no country codes found in lib/countries.ts");

rmSync(target, { recursive: true, force: true });
mkdirSync(target, { recursive: true });
const missing = [];
for (const code of codes) {
  let svg;
  try {
    svg = readFileSync(join(source, `${code}.svg`), "utf8");
  } catch {
    missing.push(code);
    continue;
  }
  // end with a newline, as the repo's end-of-file hook wants
  writeFileSync(join(target, `${code}.svg`), svg.endsWith("\n") ? svg : `${svg}\n`);
}
if (missing.length) throw new Error(`circle-flags has no flag for: ${missing.join(", ")}`);
// MIT asks for the notice to travel with the copies.
copyFileSync(join(source, "..", "LICENSE.md"), join(target, "LICENSE.md"));
const flags = readdirSync(target).filter((f) => f.endsWith(".svg")).length;
console.log(`${flags} flags and LICENSE.md written to public/flags`);
