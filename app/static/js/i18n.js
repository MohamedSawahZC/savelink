export const LANGUAGES = {
  en: { name: "English", dir: "ltr" },
  ar: { name: "العربية", dir: "rtl" },
  fr: { name: "Français", dir: "ltr" },
  es: { name: "Español", dir: "ltr" },
  pt: { name: "Português", dir: "ltr" },
  tr: { name: "Türkçe", dir: "ltr" },
  id: { name: "Bahasa Indonesia", dir: "ltr" },
  ur: { name: "اردو", dir: "rtl" },
};

const DEFAULT_LANG = "en";
const STORAGE_KEY = "lang";

const COUNTRY_LANG = {
  ar: "AE BH DJ DZ EG IQ JO KM KW LB LY MA MR OM PS QA SA SD SO SY TN YE",
  fr: "BF BJ CD CF CG CI CM FR GA GN LU MC ML NE SN TD TG",
  es: "AR BO CL CO CR CU DO EC ES GQ GT HN MX NI PA PE PR PY SV UY VE",
  pt: "AO BR CV GW MZ PT ST TL",
  tr: "TR",
  id: "ID",
  ur: "PK",
};

const ZONE_COUNTRY = {
  "Asia/Riyadh": "SA", "Asia/Dubai": "AE", "Asia/Qatar": "QA", "Asia/Bahrain": "BH", "Asia/Kuwait": "KW",
  "Asia/Muscat": "OM", "Asia/Aden": "YE", "Asia/Baghdad": "IQ", "Asia/Amman": "JO", "Asia/Beirut": "LB",
  "Asia/Damascus": "SY", "Asia/Gaza": "PS", "Asia/Hebron": "PS", "Africa/Cairo": "EG", "Africa/Tripoli": "LY",
  "Africa/Tunis": "TN", "Africa/Algiers": "DZ", "Africa/Casablanca": "MA", "Africa/Khartoum": "SD",
  "Africa/Nouakchott": "MR", "Africa/Mogadishu": "SO", "Europe/Paris": "FR", "Africa/Dakar": "SN",
  "Africa/Abidjan": "CI", "Europe/Madrid": "ES", "America/Mexico_City": "MX", "America/Bogota": "CO",
  "America/Lima": "PE", "America/Santiago": "CL", "America/Argentina/Buenos_Aires": "AR", "America/Caracas": "VE",
  "Europe/Lisbon": "PT", "America/Sao_Paulo": "BR", "Europe/Istanbul": "TR", "Asia/Jakarta": "ID",
  "Asia/Makassar": "ID", "Asia/Jayapura": "ID", "Asia/Karachi": "PK",
};

let strings = {};
let current = DEFAULT_LANG;

function languageForCountry(country) {
  return Object.keys(COUNTRY_LANG).find((lang) => COUNTRY_LANG[lang].split(" ").includes(country));
}

function readSaved() {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

export function saveLanguage(lang) {
  try {
    localStorage.setItem(STORAGE_KEY, lang);
  } catch {
    /* storage blocked: the choice lasts until reload */
  }
}

async function detectCountry() {
  // 1) Ask the server, which knows the country when behind Cloudflare
  try {
    const { country } = await (await fetch("api/locale")).json();
    if (country) return country;
  } catch {
    /* offline or blocked: fall back to the timezone */
  }

  // 2) Guess from the device timezone
  return ZONE_COUNTRY[Intl.DateTimeFormat().resolvedOptions().timeZone];
}

export async function detectLanguage() {
  // 1) A language the visitor picked before wins
  const saved = readSaved();
  if (LANGUAGES[saved]) return saved;

  // 2) Then the visitor's country
  const byCountry = languageForCountry(await detectCountry());
  if (byCountry) return byCountry;

  // 3) Then the device language list
  const byDevice = (navigator.languages || [navigator.language])
    .map((tag) => tag.toLowerCase().split("-")[0])
    .find((code) => LANGUAGES[code]);
  return byDevice || DEFAULT_LANG;
}

export async function loadLanguage(lang) {
  // 1) Load the strings, falling back to English on failure
  const code = LANGUAGES[lang] ? lang : DEFAULT_LANG;
  const response = await fetch(`locales/${code}.json`);
  strings = response.ok ? await response.json() : await (await fetch(`locales/${DEFAULT_LANG}.json`)).json();
  current = code;

  // 2) Set document language and direction
  document.documentElement.lang = code;
  document.documentElement.dir = LANGUAGES[code].dir;

  // 3) Swap every translated element
  document.querySelectorAll("[data-i18n]").forEach((el) => (el.textContent = t(el.dataset.i18n)));
  return code;
}

export function currentLanguage() {
  return current;
}

export function t(key, vars = {}) {
  const text = strings[key] ?? key;
  return text.replace(/\{(\w+)\}/g, (_, name) => vars[name] ?? "");
}
