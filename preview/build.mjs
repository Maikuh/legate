// Dev-only preview. Usage: NODE_PATH=<dir with react, react-dom, esbuild> node preview/build.mjs
import { createRequire } from "node:module";
import path from "node:path";
const require = createRequire(path.join(process.env.NODE_PATH, "x.js"));
const esbuild = require("esbuild");
const here = path.dirname(new URL(import.meta.url).pathname);
await esbuild.build({
  entryPoints: [path.join(here, "main.jsx")],
  bundle: true,
  format: "esm",
  outfile: path.join(here, "bundle.js"),
  jsx: "automatic",
  nodePaths: [process.env.NODE_PATH],
  define: { "process.env.NODE_ENV": '"development"' },
  logLevel: "warning",
  alias: { react: path.join(process.env.NODE_PATH, "react") },
});
console.log("preview/bundle.js built");
