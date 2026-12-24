// Package only the demo build. No file server, API base or Internet connection needed.
import { readFile, writeFile, readdir } from "node:fs/promises";

const dir = new URL(process.argv[2] || "./demo-dist/", import.meta.url);
const files = await readdir(new URL("assets/", dir));
const inline = async (ext) => {
  const match = files.filter(name => name.endsWith("." + ext));
  if (match.length !== 1) throw Error("The portable demo requires a single " + ext + " file.");
  return readFile(new URL("assets/" + match[0], dir), "utf8");
};
const js = await inline("js");
const css = await inline("css");
const page = (await readFile(new URL("index.html", dir), "utf8"))
  .replace(/<script [^>]*src="[^"]+\.js"><\/script>/, "")
  .replace(/<link rel="stylesheet"[^>]*>/, () => "<style>" + css + "</style>")
  .replace("</body>", () => '<script type="module">' + js.replace(/<\/script/gi, "<\\/script") + "</script></body>");
if (!page.includes(js.slice(0, 60)) || !page.includes(css.slice(0, 60)) || page.includes("./assets/")) {
  throw Error("Demo still depends on external assets");
}
await writeFile(new URL("StarCore.html", dir), page);
for (const look of ["all", "A", "B", "C", "D", "E", "F"]) {
  const name = look === "all" ? "Compare" : look;
  await writeFile(new URL(name + ".html", dir), page.replace("<head>",
    '<head><meta name="starcore-view" content="' + look + '">'));
}
console.log("Portable previews: " + dir.pathname + "{Compare,StarCore,A,B,C,D,E,F}.html");
