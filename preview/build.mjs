// Dev-only preview of dist/index.js with a simulated backend. Usage: pnpm run preview
import path from "node:path";
import * as esbuild from "esbuild";

const here = import.meta.dirname;
await esbuild.build({
  entryPoints: [path.join(here, "main.jsx")],
  bundle: true,
  format: "esm",
  outfile: path.join(here, "bundle.js"),
  jsx: "automatic",
  define: { "process.env.NODE_ENV": '"development"' },
  logLevel: "warning",
});

if (process.argv.includes("--serve")) {
  const context = await esbuild.context({});
  const { port } = await context.serve({ servedir: here, host: "127.0.0.1", port: 8766 });
  console.log(`Preview at http://127.0.0.1:${port}/ (see the scenarios in preview/mock.js)`);
}
