// Shared helpers. The build concatenates these modules into one scope.
const API = "/api/plugins/omr-decide/";
const desktop = false;
const tabs = [
  ["overview", "Vue d’ensemble"],
  ["decisions", "Décisions"],
  ["settings", "Réglages"],
];
const modes = { economy: "Éco", balanced: "Équilibré", quality: "Qualité" };
const sourceNames = { chat: "Chats", engine: "Modèles OMR" };
const statuses = { ok: "Réussie", error: "Erreur", cancelled: "Annulée" };
const reasons = {
  tool_continuity: "Suite d’outil : même modèle",
  task_requirement: "Difficulté de la demande",
  continuity_cost: "Même modèle : changer coûterait plus",
  tool_delegation: "Suite d’outil confiée à un modèle plus simple",
  conversation_floor: "Niveau gardé pour la conversation",
};
function reason(value) {
  if (value == null) return "Aucune raison enregistrée";
  if (value.startsWith("score<")) return "Difficulté sous " + value.slice(6).replace(".", ",");
  if (value.startsWith("score>="))
    return "Difficulté à partir de " + value.slice(7).replace(".", ",");
  return reasons[value] || "Autre raison";
}
function number(value, digits = 2) {
  if (value == null || !Number.isFinite(Number(value))) return "non mesuré";
  // The app's font draws the narrow space with no width: 1 024 would read 1024.
  return new Intl.NumberFormat("fr-FR", { maximumFractionDigits: digits })
    .format(value)
    .replace(/\u202f/g, "\u00a0");
}
function compact(value) {
  if (value == null) return "non mesuré";
  if (Math.abs(value) >= 1e9) return number(value / 1e9, 1) + " Md";
  if (Math.abs(value) >= 1e6) return number(value / 1e6, 1) + " M";
  if (Math.abs(value) >= 1e3) return number(value / 1e3, 1) + " k";
  return number(value, 0);
}
function money(value) {
  if (value == null || !Number.isFinite(Number(value))) return "non mesuré";
  if (value !== 0 && Math.abs(value) < 0.01) return (value < 0 ? "− " : "") + "< 0,01 $";
  return (
    new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(
      value,
    ) + " $"
  );
}
function percent(value) {
  if (value == null) return "non mesuré";
  const n = value * 100;
  if (n !== 0 && Math.abs(n) < 0.1) return "< 0,1 %";
  return number(n, Math.abs(n) >= 10 ? 0 : 1) + " %";
}
function duration(value) {
  if (value == null) return "non mesuré";
  return value >= 1000
    ? new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(
        value / 1000,
      ) + " s"
    : number(value, 0) + " ms";
}
const modelName = (value) =>
  value == null || value === "null" ? "Aucun modèle (demande refusée)" : value;
const effortNames = {
  low: "Faible",
  medium: "Moyen",
  high: "Élevé",
  xhigh: "Très élevé",
  max: "Maximal",
  none: "Aucun",
};
const effortName = (value, source) =>
  value == null || value === "unset"
    ? source === "chat"
      ? "Celui du chat"
      : "Non précisé"
    : effortNames[value] || value;
function date(value) {
  if (!value) return "non mesuré";
  const parsed = new Date(value);
  if (isNaN(parsed)) return "non mesuré";
  const time = new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit" }).format(
    parsed,
  );
  const now = new Date();
  return parsed.toDateString() === now.toDateString()
    ? time
    : new Intl.DateTimeFormat("fr-FR", { day: "2-digit", month: "2-digit" }).format(parsed) +
        " " +
        time;
}
function shortDate(value, hourly = false) {
  const d = new Date(value);
  if (isNaN(d)) return "";
  return hourly
    ? d.getHours() + " h"
    : new Intl.DateTimeFormat("fr-FR", { day: "2-digit", month: "2-digit" }).format(d);
}
function getAddress() {
  const params = new URLSearchParams(desktop ? location.hash.split("?")[1] || "" : location.search);
  return {
    tab: tabs.some((t) => t[0] === params.get("tab")) ? params.get("tab") : "overview",
    days: [1, 7, 30, 90].includes(+params.get("days")) ? +params.get("days") : 7,
    ...Object.fromEntries(
      ["source", "model", "effort", "mode", "status", "metric"].map((k) => [
        k,
        params.get(k) || null,
      ]),
    ),
  };
}
function putAddress(address) {
  const params = new URLSearchParams();
  Object.entries(address).forEach(([key, value]) => {
    if (value != null && value !== "") params.set(key, value);
  });
  if (desktop) {
    if (location.hash.startsWith("#/omr"))
      history.pushState({}, "", location.pathname + location.search + "#/omr?" + params);
  } else {
    const url = new URL(location.href);
    url.search = params;
    history.pushState({}, "", url);
  }
}
function statusOf(error) {
  return (
    error?.status ||
    Number((String(error?.message || "").match(/(?:^|\b)(404|409|422|502):/) || [])[1])
  );
}
function messageOf(error) {
  let value = error?.detail ?? error?.message;
  try {
    value = JSON.parse(String(value).replace(/^.*?\b(?:404|409|422|502):\s*/, ""));
  } catch (_) {}
  return typeof value === "object"
    ? value.detail?.message || value.message || "La demande a échoué."
    : value || "La demande a échoué.";
}
const api = (path, options) => SDK.fetchJSON(API + path, options);
const post = (path, body) =>
  api(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
