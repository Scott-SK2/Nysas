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
