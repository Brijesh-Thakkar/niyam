/** Classes that more than one part of the page uses. */

const FOCUS =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-violet-700 dark:focus-visible:outline-violet-300";
export const BUTTON = `min-h-11 cursor-pointer rounded-md bg-violet-700 px-4 py-2 font-medium text-white hover:bg-violet-800 disabled:cursor-not-allowed disabled:bg-stone-600 ${FOCUS}`;
export const LINK = `rounded-sm text-violet-800 underline underline-offset-2 hover:decoration-2 dark:text-violet-300 ${FOCUS}`;
export const FIELD = `rounded-md border border-stone-500 bg-white px-3 py-2 dark:border-stone-400 dark:bg-stone-800 ${FOCUS}`;
export const BOX = "rounded-md border border-stone-400 p-4 dark:border-stone-500";
export const QUIET = "text-stone-700 dark:text-stone-300";
