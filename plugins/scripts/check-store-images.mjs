// Checks the store images in plugins/store (made by store-images.mjs) against
// what the Chrome Web Store, Firefox Add-ons and Edge Add-ons accept: every
// image listed in images.json and every PNG listed, the size each kind must
// be, 24-bit PNG with no alpha channel (the Chrome Web Store refuses alpha),
// and each extension having the screenshots and small promo tile its listing
// needs. Run from the repo root: node plugins/scripts/check-store-images.mjs
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

const dir = "plugins/store";
const EXTENSIONS = ["browser-extension", "lms-connector"];
// What each file name means, and the sizes the stores take for it.
const KINDS = [
  { match: /^screenshot-\d+\.png$/, name: "screenshot", sizes: [[1280, 800], [640, 400]] },
  { match: /^promo-small\.png$/, name: "small promo tile", sizes: [[440, 280]] },
  { match: /^marquee\.png$/, name: "marquee", sizes: [[1400, 560]] },
];
const MAX_BYTES = 2 * 1024 * 1024;

let failures = 0;
const fail = (msg) => {
  console.error(`✗ ${msg}`);
  failures += 1;
};

/** Width, height, bit depth and colour type from a PNG's header, or null if it isn't one. */
function pngHeader(buf) {
  const sig = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
  if (buf.length < 29 || sig.some((b, i) => buf[i] !== b) || buf.toString("ascii", 12, 16) !== "IHDR") return null;
  return { width: buf.readUInt32BE(16), height: buf.readUInt32BE(20), depth: buf[24], color: buf[25] };
}

const manifest = JSON.parse(readFileSync(join(dir, "images.json"), "utf8"));
const listed = new Set();
for (const img of manifest.images) {
  listed.add(img.file);
  const path = join(dir, img.file);
  if (!existsSync(path)) {
    fail(`${img.file} is listed but missing. Run node plugins/scripts/store-images.mjs`);
    continue;
  }
  if (!img.alt || img.alt.length < 10) fail(`${img.file}: describe it in "alt"`);
  const name = img.file.split("/").pop();
  const kind = KINDS.find((k) => k.match.test(name));
  if (!kind) {
    fail(`${img.file}: name it screenshot-N.png, promo-small.png or marquee.png`);
    continue;
  }
  const buf = readFileSync(path);
  const head = pngHeader(buf);
  if (!head) {
    fail(`${img.file} isn't a PNG`);
    continue;
  }
  if (!kind.sizes.some(([w, h]) => w === head.width && h === head.height)) {
    fail(`${img.file}: a ${kind.name} must be ${kind.sizes.map((s) => s.join("×")).join(" or ")}, not ${head.width}×${head.height}`);
  }
  if (head.width !== img.width || head.height !== img.height) fail(`${img.file}: images.json says ${img.width}×${img.height}`);
  if (head.depth !== 8 || head.color !== 2) fail(`${img.file}: must be 24-bit RGB with no alpha (got depth ${head.depth}, colour type ${head.color})`);
  if (statSync(path).size > MAX_BYTES) fail(`${img.file} is over 2 MB`);
}

for (const ext of EXTENSIONS) {
  const files = existsSync(join(dir, ext)) ? readdirSync(join(dir, ext)) : [];
  for (const f of files) {
    if (f.endsWith(".png") && !listed.has(`${ext}/${f}`)) fail(`${ext}/${f} isn't in images.json`);
  }
  const shots = files.filter((f) => /^screenshot-\d+\.png$/.test(f));
  if (shots.length < 1 || shots.length > 5) fail(`${ext}: the Chrome Web Store takes 1 to 5 screenshots (has ${shots.length})`);
  if (!files.includes("promo-small.png")) fail(`${ext}: the Chrome Web Store needs promo-small.png (440×280)`);
}

if (failures) {
  console.error(`\n${failures} problem(s) with the store images`);
  process.exit(1);
}
console.log(`Store images are ready (${manifest.images.length} images for ${EXTENSIONS.length} extensions)`);
