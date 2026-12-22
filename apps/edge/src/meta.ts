/** The response of `GET /api/v1/meta`. The Worker and the page both check it (SEC-16). */
export interface Meta {
  service: "niyam-api";
  /** Today's date in India, as YYYY-MM-DD. */
  today_ist: string;
  database: "ok";
  /** The live release of the rules. None exists yet. */
  release: null;
}

/** Return the value if it has exactly the expected fields, otherwise undefined. */
export function parseMeta(value: unknown): Meta | undefined {
  if (typeof value !== "object" || value === null) return undefined;
  const { service, today_ist, database, release, ...unknownFields } = value as Record<
    string,
    unknown
  >;
  if (Object.keys(unknownFields).length > 0) return undefined;
  if (service !== "niyam-api" || database !== "ok" || release !== null) return undefined;
  if (typeof today_ist !== "string" || !isDate(today_ist)) return undefined;
  return { service, today_ist, database, release };
}

function isDate(text: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return false;
  const date = new Date(`${text}T00:00:00Z`);
  // The second check refuses days such as 30 February, which would move to March.
  return !Number.isNaN(date.valueOf()) && date.toISOString().startsWith(text);
}
