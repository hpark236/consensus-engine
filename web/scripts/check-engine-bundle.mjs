// Fails the engine build if any demo code or scripted data made it into the bundle.
// The demo build (VITE_SITE=demo) is exempt: scripted data is its whole point.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

if (process.env.VITE_SITE === "demo") process.exit(0);
const dir = process.argv[2] ?? "dist";
const MARKERS = ["consensus-engine-demo-build", "demo-cpi-aug-above-28", "Wizard-of-Oz"];
const files = [];
const walk = (d) => readdirSync(d).forEach((f) => (statSync(join(d, f)).isDirectory() ? walk(join(d, f)) : files.push(join(d, f))));
walk(dir);
const hits = files.flatMap((f) => MARKERS.filter((m) => readFileSync(f, "utf8").includes(m)).map((m) => `${f}: ${m}`));
if (hits.length) {
  console.error("Engine bundle contains demo content:\n" + hits.join("\n"));
  process.exit(1);
}
console.log(`engine bundle clean: ${files.length} files, no demo content`);
