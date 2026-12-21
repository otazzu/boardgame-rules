// Copy the PDF.js WASM decoders (JPEG 2000, JBIG2, ICC) into `public/`
// so the PDF.js worker can fetch them at `/pdfjs/wasm/`. Turbopack only
// bundles the worker script, not the sibling `.wasm` assets it resolves
// through the `wasmUrl` document option.
import { cpSync, mkdirSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const pdfjsRoot = dirname(require.resolve("pdfjs-dist/package.json"));
const source = join(pdfjsRoot, "wasm");
const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const destination = join(root, "public", "pdfjs", "wasm");

rmSync(destination, { recursive: true, force: true });
mkdirSync(destination, { recursive: true });
cpSync(source, destination, { recursive: true });

console.log(`Copied PDF.js wasm assets to ${destination}`);
