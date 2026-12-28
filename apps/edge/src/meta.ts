/** The response of `GET /api/v1/meta`. The Worker and the page both check it (SEC-16). */

import {
  type Check,
  count,
  day,
  exactly,
  fields,
  flag,
  list,
  nullable,
  oneOf,
  text,
} from "./shape.ts";

export const ENTITY_TYPES = [
  "commercial_bank",
  "small_finance_bank",
  "urban_cooperative_bank",
  "nbfc",
] as const;
export type EntityType = (typeof ENTITY_TYPES)[number];
export const entityType: Check<EntityType> = oneOf(...ENTITY_TYPES);
export const releaseId = text(40);

/** The live release of the rules. */
export interface Release {
  release_id: string;
  /** When the oldest of its pages was read from RBI's site, as YYYY-MM-DD. */
  corpus_date: string;
  topics: string[];
  entity_types: EntityType[];
}

export interface Meta {
  service: "niyam-api";
  /** Today's date in India, as YYYY-MM-DD. */
  today_ist: string;
  database: "ok";
  release: Release | null;
  takes_questions: boolean;
  questions_left_today: number;
  /** True only on the builder's computer, where the rules are invented. */
  is_demo: boolean;
}

/** What the page gets. The Worker adds what only it knows. */
export interface SiteMeta extends Meta {
  /** Null if the check against bots isn't set up. Then no question is taken. */
  turnstile_site_key: string | null;
}

const META = {
  service: exactly("niyam-api"),
  today_ist: day,
  database: exactly("ok"),
  release: nullable(
    fields<Release>({
      release_id: releaseId,
      corpus_date: day,
      topics: list(text(200), 50),
      entity_types: list(entityType, ENTITY_TYPES.length),
    }),
  ),
  takes_questions: flag,
  questions_left_today: count(1_000),
  is_demo: flag,
};

export const isMeta: Check<Meta> = fields<Meta>(META);
export const isSiteMeta: Check<SiteMeta> = fields<SiteMeta>({
  ...META,
  turnstile_site_key: nullable(text(200)),
});
