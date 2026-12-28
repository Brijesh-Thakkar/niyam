// @vitest-environment node
import { ESLint } from "eslint";
import { expect, it, vi } from "vitest";

// The first test loads ESLint and TypeScript, which can take many seconds on a busy machine.
vi.setConfig({ testTimeout: 60_000 });

const root = `${import.meta.dirname}/../../..`;

/** Lint some code as if it were in app.tsx, and return the messages about raw HTML. */
async function rawHtmlErrors(code: string): Promise<string[]> {
  const eslint = new ESLint({
    cwd: root,
    ruleFilter: ({ ruleId }) => ruleId === "no-restricted-syntax",
  });
  const [result] = await eslint.lintText(code, { filePath: `${root}/apps/web/src/layout.tsx` });
  return result?.messages.map(({ message }) => message) ?? [];
}

it.each([
  "export const a = <p dangerouslySetInnerHTML={{ __html: '' }} />;",
  "export const a = <p {...{ dangerouslySetInnerHTML: { __html: '' } }} />;",
  "export const a = <p {...{ 'dangerouslySetInnerHTML': { __html: '' } }} />;",
  "document.body.innerHTML = '';",
  "document.body.insertAdjacentHTML('beforeend', '');",
])("lint refuses raw HTML: %s", async (code) => {
  const errors = await rawHtmlErrors(code);
  expect(errors.length).toBeGreaterThan(0);
  for (const error of errors) expect(error).toContain("SEC-07");
});

it("lint accepts plain text", async () => {
  expect(await rawHtmlErrors("export const a = <p>{'<b>'}</p>;")).toEqual([]);
});
