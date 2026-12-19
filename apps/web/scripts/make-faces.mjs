// Renders the three gender cards' faces into public/onboarding/faces/{female,male,non-binary}.svg.
// Art: Open Peeps by Pablo Stanley (CC0 1.0), rendered with DiceBear (MIT, @dicebear/core and
// @dicebear/open-peeps devDependencies). Everything is fixed (seed, hair, face, colours) so the
// output is deterministic. Skin and clothing are neutral greys; the linework and hair stay black
// (Open Peeps has no hair colour option); no facial hair, accessories or mask. Run once after changing the options:
//   node scripts/make-faces.mjs
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { createAvatar } from "@dicebear/core";
import * as openPeeps from "@dicebear/open-peeps";

const target = join(dirname(fileURLToPath(import.meta.url)), "..", "public", "onboarding", "faces");

const GREYS = { skinColor: ["d9d6d2"], clothingColor: ["9a9793"] };
const FACES = {
  female: { head: ["long"], face: ["smile"] },
  male: { head: ["short2"], face: ["calm"] },
  "non-binary": { head: ["medium1"], face: ["calm"] },
};

mkdirSync(target, { recursive: true });
for (const [name, look] of Object.entries(FACES)) {
  const svg = createAvatar(openPeeps, {
    seed: name,
    ...look,
    ...GREYS,
    backgroundColor: [],
    facialHairProbability: 0,
    accessoriesProbability: 0,
    maskProbability: 0,
  }).toString();
  writeFileSync(join(target, `${name}.svg`), `${svg}\n`);
}
