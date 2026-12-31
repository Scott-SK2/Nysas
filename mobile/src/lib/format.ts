const LOCALE = "fr-BE";

function part(date: Date, zone: string, options: Intl.DateTimeFormatOptions) {
  return new Intl.DateTimeFormat(LOCALE, { timeZone: zone, ...options }).format(date);
}

/** « 14h », « 14h30 » */
export function time(iso: string, zone: string) {
  const [hour, minute] = part(new Date(iso), zone, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).split(":");
  return `${Number(hour)}h${minute === "00" ? "" : minute}`;
}

/** « jeudi 20 mai 2027 » */
export function day(iso: string, zone: string) {
  return part(new Date(iso), zone, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
}

/** « 20 mai 2027 à 14h » */
export function moment(iso: string, zone: string) {
  return `${part(new Date(iso), zone, { day: "numeric", month: "long", year: "numeric" })} à ${time(iso, zone)}`;
}

/** Clé de jour (AAAA-MM-JJ) dans le fuseau donné, pour regrouper. */
export function dayKey(iso: string | Date, zone: string) {
  return new Intl.DateTimeFormat("en-CA", { timeZone: zone }).format(new Date(iso));
}

/** Valeur d'un champ datetime-local vers ISO 8601 avec le décalage du navigateur. */
export function localToIso(value: string) {
  return new Date(value).toISOString();
}

export function addDays(date: Date, days: number) {
  const copy = new Date(date);
  copy.setDate(copy.getDate() + days);
  return copy;
}

export function startOfDay(date: Date) {
  const copy = new Date(date);
  copy.setHours(0, 0, 0, 0);
  return copy;
}

/** ISO 8601 vers la valeur d'un champ datetime-local, dans le fuseau du navigateur. */
export function isoToLocal(iso: string) {
  const date = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** « 2027-05-20 14:00 » saisi à la main, dans le fuseau du téléphone, vers ISO 8601. undefined si invalide. */
export function parseLocal(text: string): string | undefined {
  const match = /^\s*(\d{4})-(\d{1,2})-(\d{1,2})[ T](\d{1,2})[:h](\d{2})\s*$/.exec(text);
  if (!match) return undefined;
  const [year, month, dayOfMonth, hour, minute] = match.slice(1).map(Number) as [number, number, number, number, number];
  const date = new Date(year, month - 1, dayOfMonth, hour, minute);
  if (date.getMonth() !== month - 1 || date.getDate() !== dayOfMonth || hour > 23 || minute > 59) return undefined;
  return date.toISOString();
}
