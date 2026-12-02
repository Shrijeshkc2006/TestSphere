// SQLite timestamps returned by the API are UTC and may omit the zone.
export function apiDate(value) {
  const needsZone =
    typeof value === "string" &&
    /^\d{4}-\d\d-\d\d[T ]/.test(value) &&
    !/(Z|[+-]\d\d:?\d\d)$/i.test(value);
  return new Date(needsZone ? value + "Z" : value);
}
export function timeAgo(value) {
  if (!value) return "—";
  const minutes = Math.floor((Date.now() - apiDate(value).getTime()) / 60000);
  if (!Number.isFinite(minutes)) return "—";
  if (minutes < 1) return "just now";
  if (minutes < 60) return minutes + "m ago";
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? hours + "h ago" : Math.floor(hours / 24) + "d ago";
}
