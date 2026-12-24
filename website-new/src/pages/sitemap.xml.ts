import type { APIRoute } from "astro";

const siteUrl = "https://xinghe.aihop.org";
const lastmod = "2026-08-04";
const paths = ["", "solutions", "solutions/telegram-multi-account-management", "solutions/telegram-group-monitoring", "solutions/telegram-group-messaging", "workflow", "scenarios", "pricing"];

const escapeXml = (value: string) => value.replaceAll("&", "&amp;").replaceAll('"', "&quot;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");

const urlEntry = (lang: "zh" | "en", path: string) => {
  const suffix = path ? `${path}/` : "";
  const loc = `${siteUrl}/${lang}/${suffix}`;
  const zhUrl = `${siteUrl}/zh/${suffix}`;
  const enUrl = `${siteUrl}/en/${suffix}`;
  const priority = path === "" ? (lang === "zh" ? "1.0" : "0.9") : path === "solutions" ? (lang === "zh" ? "0.9" : "0.8") : (lang === "zh" ? "0.8" : "0.7");
  return `  <url>
    <loc>${escapeXml(loc)}</loc>
    <lastmod>${lastmod}</lastmod>
    <changefreq>${path === "" ? "weekly" : "monthly"}</changefreq>
    <priority>${priority}</priority>
    <xhtml:link rel="alternate" hreflang="zh-CN" href="${escapeXml(zhUrl)}" />
    <xhtml:link rel="alternate" hreflang="en" href="${escapeXml(enUrl)}" />
  </url>`;
};

export const GET: APIRoute = () => {
  const entries = paths.flatMap((path) => [urlEntry("zh", path), urlEntry("en", path)]).join("\n");
  const body = `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">
${entries}
</urlset>\n`;
  return new Response(body, { headers: { "Content-Type": "application/xml; charset=utf-8" } });
};
