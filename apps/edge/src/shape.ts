/** Small strict checks for JSON that comes from somewhere else (SEC-16). */

export type Check<T> = (value: unknown) => value is T;

/** Any text up to this many UTF-16 units. */
export function text(most: number): Check<string> {
  return (value): value is string => typeof value === "string" && value.length <= most;
}

/** Text that matches the whole pattern. The pattern needs its own ^ and $. */
export function matching(pattern: RegExp): Check<string> {
  return (value): value is string => typeof value === "string" && pattern.test(value);
}

export function oneOf<const T extends string>(...allowed: T[]): Check<T> {
  return (value): value is T => allowed.some((one) => one === value);
}

export function exactly<const T extends string | boolean | null>(expected: T): Check<T> {
  return (value): value is T => value === expected;
}

export function count(most: number): Check<number> {
  return (value): value is number =>
    typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= most;
}

export const flag: Check<boolean> = (value) => typeof value === "boolean";

/** A real day, as YYYY-MM-DD. */
export const day: Check<string> = (value): value is string => {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(`${value}T00:00:00Z`);
  // The second check refuses days such as 30 February, which would move to March.
  return !Number.isNaN(date.valueOf()) && date.toISOString().startsWith(value);
};

export function nullable<T>(check: Check<T>): Check<T | null> {
  return (value): value is T | null => value === null || check(value);
}

export function list<T>(check: Check<T>, most: number): Check<T[]> {
  return (value): value is T[] =>
    Array.isArray(value) && value.length <= most && value.every((one) => check(one));
}

/** An object with exactly these fields: none missing, and none unknown. */
export function fields<T extends object>(checks: { [Name in keyof T]: Check<T[Name]> }): Check<T> {
  const names = Object.keys(checks) as (keyof T & string)[];
  return (value): value is T => {
    if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
    const given = value as Record<string, unknown>;
    return (
      Object.keys(given).length === names.length &&
      names.every((name) => Object.hasOwn(given, name) && checks[name](given[name]))
    );
  };
}
