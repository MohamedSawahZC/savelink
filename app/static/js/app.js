import { createDropdown } from "./dropdown.js";
import { LANGUAGES, currentLanguage, detectLanguage, loadLanguage, saveLanguage, t } from "./i18n.js";

const $ = (id) => document.getElementById(id);
const state = { url: "", info: null, poll: null, status: null };
const GLOBE = '<svg class="globe" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Zm0 0c2.5 2.4 3.8 5.4 3.8 9s-1.3 6.6-3.8 9m0-18C9.5 5.4 8.2 8.4 8.2 12s1.3 6.6 3.8 9M3.5 9h17M3.5 15h17" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>';
const QUALITY_NAMES = { 2160: "4K", 1440: "2K", 1080: "Full HD", 720: "HD" };

const languagePicker = createDropdown($("lang"), {
  label: "Language",
  icon: GLOBE,
  onChange: (lang) => {
    saveLanguage(lang);
    switchLanguage(lang);
  },
});
const qualityPicker = createDropdown($("height"), { label: "Quality" });

function setStatus(key, tone = "", vars = {}) {
  state.status = key ? { key, tone, vars } : null;
  $("status").textContent = key ? t(key, vars) : "";
  $("status").className = `status ${tone}`.trim();
}

function setWorking(on) {
  $("paste").classList.toggle("working", on);
  $("check").disabled = on;
  $("download").disabled = on;
}

function errorKey(body) {
  return ["bad_link", "too_large", "rate_limited", "one_at_a_time", "busy"].includes(body?.code) ? body.code : "failed";
}

function selectedKind() {
  return document.querySelector("input[name=kind]:checked").value;
}

function toggleQuality() {
  $("qualityRow").hidden = selectedKind() === "audio" || !state.info?.heights.length;
}

function renderResult() {
  const info = state.info;
  if (!info) return;

  // 1) Fill title, site and thumbnail
  $("title").textContent = info.title;
  $("site").textContent = info.site;
  $("thumb").hidden = !info.thumbnail;
  if (info.thumbnail) $("thumb").src = info.thumbnail;

  // 2) Show the playlist note and matching button text
  $("count").hidden = !info.is_playlist;
  $("count").textContent = info.is_playlist ? t("items", { n: info.count }) : "";
  $("download").textContent = t(info.is_playlist ? "downloadAll" : "download");

  // 3) Offer the qualities the site has
  const previous = info.heights.includes(Number(qualityPicker.value)) ? qualityPicker.value : "";
  qualityPicker.setOptions(
    [{ value: "", label: t("best") }, ...info.heights.map((h) => ({ value: String(h), label: `${h}p`, hint: QUALITY_NAMES[h] }))],
    previous,
  );
  qualityPicker.setLabel(t("quality"));
  toggleQuality();
  $("result").hidden = false;
}

async function checkLink(event) {
  event.preventDefault();

  // 1) Reset and show progress
  state.url = $("url").value.trim();
  state.info = null;
  $("result").hidden = true;
  setWorking(true);
  setStatus("checking");

  // 2) Ask the server what the link contains
  try {
    const response = await fetch("api/info", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: state.url }),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) return setStatus(errorKey(body), "error");

    // 3) Show the choices
    state.info = body;
    setStatus("found", "ok");
    renderResult();
    $("result").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch {
    setStatus("offline", "error");
  } finally {
    setWorking(false);
  }
}

function readCookie(name) {
  return document.cookie.split("; ").find((c) => c.startsWith(`${name}=`))?.split("=")[1];
}

function finishDownload(key, tone) {
  clearInterval(state.poll);
  setWorking(false);
  setStatus(key, tone);
}

function startDownload() {
  // 1) Build the download URL with a one-time token
  const token = crypto.getRandomValues(new Uint32Array(2)).join("");
  const params = new URLSearchParams({ url: state.url, kind: selectedKind(), token });
  if (qualityPicker.value && !$("qualityRow").hidden) params.set("height", qualityPicker.value);

  // 2) Let the hidden frame fetch it so the browser saves the file natively
  setWorking(true);
  setStatus("preparing");
  $("sink").src = `api/download?${params}`;

  // 3) Stop the spinner once the server marks this token as sent
  clearInterval(state.poll);
  state.poll = setInterval(() => {
    if (readCookie("dl") === token) finishDownload("started", "ok");
  }, 500);
}

function onFrameLoad() {
  const text = $("sink").contentDocument?.body?.textContent;
  if (!text) return;
  let body = {};
  try {
    body = JSON.parse(text);
  } catch {
    /* non-JSON error page: show the generic message */
  }
  finishDownload(errorKey(body), "error");
}

async function pasteFromClipboard() {
  // 1) Read the clipboard
  try {
    const text = (await navigator.clipboard.readText()).trim();
    if (!text) return setStatus("clipboardEmpty", "error");

    // 2) Fill the field and check the link right away
    $("url").value = text;
    $("paste").requestSubmit();
  } catch {
    $("url").focus();
  }
}

async function switchLanguage(lang) {
  // 1) Load the new strings
  await loadLanguage(lang);
  languagePicker.setValue(currentLanguage());
  languagePicker.setLabel(t("language"));

  // 2) Redraw dynamic text in the new language
  renderResult();
  if (state.status) setStatus(state.status.key, state.status.tone, state.status.vars);
}

async function init() {
  // 1) Fill the language picker
  languagePicker.setOptions(
    Object.entries(LANGUAGES).map(([code, { name }]) => ({ value: code, label: name, hint: code.toUpperCase(), lang: code })),
  );

  // 2) Wire up the controls
  $("paste").addEventListener("submit", checkLink);
  $("download").addEventListener("click", startDownload);
  $("sink").addEventListener("load", onFrameLoad);
  document.querySelectorAll("input[name=kind]").forEach((el) => el.addEventListener("change", toggleQuality));
  if (navigator.clipboard?.readText) {
    $("pasteBtn").hidden = false;
    $("pasteBtn").addEventListener("click", pasteFromClipboard);
  }

  // 3) Pick the starting language: saved, then country, then device
  await switchLanguage(await detectLanguage());
}

init();
