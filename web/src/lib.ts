export function parseTime(iso: string): Date {
  // Servers on SQLite return naive UTC timestamps; treat missing zone as UTC.
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + "Z");
}

export function timeAgo(iso: string): string {
  const s = (Date.now() - parseTime(iso).getTime()) / 1000;
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  if (s < 86400 * 7) return `${Math.round(s / 86400)}d ago`;
  return parseTime(iso).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

export const fullTime = (iso: string) => parseTime(iso).toLocaleString();
export const timeOfDay = (iso: string) => parseTime(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export function dayLabel(iso: string): string {
  const d = parseTime(iso);
  const today = new Date();
  const yest = new Date(Date.now() - 86400000);
  if (d.toDateString() === today.toDateString()) return "Today";
  if (d.toDateString() === yest.toDateString()) return "Yesterday";
  return d.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "?") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

export function hue(seed: string): number {
  let h = 0;
  for (const c of seed) h = (h * 31 + c.charCodeAt(0)) % 360;
  return h;
}

/** Markdown to a short plain-text snippet for list rows. */
export function plain(md: string): string {
  return md
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/(^|\s)_+([^_\n]+)_+(?=\s|$)/g, "$1$2") // _emphasis_ only; keep snake_case identifiers
    .replace(/[#>*`~|]/g, "")
    .replace(/^\s*[-+]\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim();
}

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

export const THEME_KEY = "tap_theme";
export type Theme = "dark" | "light";
export function currentTheme(): Theme {
  return (document.documentElement.dataset.theme as Theme) || "dark";
}
export function applyTheme(t: Theme) {
  document.documentElement.dataset.theme = t;
  localStorage.setItem(THEME_KEY, t);
}
export function initTheme() {
  const saved = localStorage.getItem(THEME_KEY) as Theme | null;
  document.documentElement.dataset.theme =
    saved ?? (window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark");
}

export function timeLeft(iso: string): string {
  const ms = parseTime(iso).getTime() - Date.now();
  if (ms <= 0) return "expired";
  const m = Math.round(ms / 60000);
  if (m < 60) return `${Math.max(m, 1)} min left`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h} h ${m % 60} min left` : `${Math.round(h / 24)} d left`;
}
