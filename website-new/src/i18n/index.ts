export const languages = ["zh", "en"] as const;
export type Lang = (typeof languages)[number];

export const defaultLang: Lang = "zh";

export function isLang(value: string | undefined): value is Lang {
  return value === "zh" || value === "en";
}

export function getLangFromParams(params: Record<string, string | undefined>): Lang {
  return isLang(params.lang) ? params.lang : defaultLang;
}

export function localizedPath(lang: Lang, path = "") {
  const normalized = path.replace(/^\/+|\/+$/g, "");
  return normalized ? `/${lang}/${normalized}/` : `/${lang}/`;
}

export function alternateLang(lang: Lang): Lang {
  return lang === "zh" ? "en" : "zh";
}
