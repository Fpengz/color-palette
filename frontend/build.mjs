import { build } from "esbuild";
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";

const root = "app/static";
await mkdir(root, { recursive: true });
await build({
  entryPoints: { app: "frontend/src/main.js", records: "frontend/src/records.js" },
  outdir: root,
  bundle: true,
  format: "esm",
  minify: true,
  target: "es2021",
  supported: { "template-literal": false },
  banner: { js: "// Generated from frontend/src by npm run build. See ui-licenses.txt." },
});
for (const file of ["index.html", "records.html"]) await copyFile("frontend/" + file, root + "/" + file);
for (const file of ["styles.css", "agent.css", "records.css"]) {
  await copyFile("frontend/src/styles/" + file, root + "/" + file);
}

const font = "@fontsource-variable/manrope";
await copyFile("node_modules/" + font + "/files/manrope-latin-wght-normal.woff2", root + "/manrope.woff2");
const licenses = await Promise.all(["lucide", "lit-html", font].map(async name =>
  name + "\n\n" + await readFile("node_modules/" + name + "/LICENSE", "utf8")));
await writeFile(root + "/ui-licenses.txt", licenses.join("\n\n"));
