import * as esbuild from "esbuild";

const isWatch = process.argv.includes("--watch");

const common = {
  bundle: true,
  format: "esm",
  target: "es2020",
  minify: !isWatch,
  jsxFactory: "h",
  jsxFragment: "Fragment",
  loader: { ".jsx": "jsx" },
  charset: "utf8",
};

const entries = [
  { entryPoints: ["home_brain/static/src/home-app.jsx"], outfile: "home_brain/static/dist/home.js" },
  { entryPoints: ["home_brain/static/src/app.jsx"], outfile: "home_brain/static/dist/app.js" },
  { entryPoints: ["home_brain/static/src/thermal-app.jsx"], outfile: "home_brain/static/dist/thermal.js" },
  { entryPoints: ["home_brain/static/src/config-app.jsx"], outfile: "home_brain/static/dist/config.js" },
];

if (isWatch) {
  for (const entry of entries) {
    const ctx = await esbuild.context({ ...common, ...entry });
    await ctx.watch();
  }
  console.log("Watching for changes...");
} else {
  for (const entry of entries) {
    await esbuild.build({ ...common, ...entry });
  }
  console.log("Build complete.");
}
