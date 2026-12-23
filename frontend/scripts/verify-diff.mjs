/**
 * Zero-dep Node verification for diffJapanese / diffEnglish (no vitest in this package).
 * Transpiles frontend/src/diff.ts with the local typescript package.
 */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(import.meta.url);
const ts = require(path.join(root, "node_modules/typescript/lib/typescript.js"));

const source = readFileSync(path.join(root, "src/diff.ts"), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
});

const {
  diffJapanese,
  diffEnglish,
  normalizeEnglishWord,
  significantJapaneseChars,
} = await import(`data:text/javascript,${encodeURIComponent(outputText)}`);

// Japanese: trailing 。 and whitespace ignored
{
  const r = diffJapanese("新しい自転車が欲しい", "新しい自転車が欲しいです。");
  assert.equal(r.exactMatch, false);
  assert.ok(r.segments.some((s) => s.kind === "ins" && s.text.includes("です")));
}

{
  const r = diffJapanese("新しい自転車が欲しい", "新しい自転車が欲しい。");
  assert.equal(r.exactMatch, true);
  assert.deepEqual(r.segments, [{ kind: "same", text: "新しい自転車が欲しい" }]);
}

{
  const r = diffJapanese("新しい 自転車が欲しい", "新しい自転車が欲しい");
  assert.equal(r.exactMatch, true);
}

{
  const r = diffJapanese("新しい自転車がほしい", "新しい自転車が欲しい");
  assert.equal(r.exactMatch, false);
  assert.ok(r.segments.some((s) => s.kind === "del"));
  assert.ok(r.segments.some((s) => s.kind === "ins"));
}

{
  assert.deepEqual(significantJapaneseChars("こんにちは。"), Array.from("こんにちは"));
  assert.deepEqual(significantJapaneseChars("  a  b 。"), Array.from("ab"));
}

// English: case + trailing punct ignored; same uses reference text
{
  const r = diffEnglish("i want a new bike", "I want a new bike.");
  assert.equal(r.exactMatch, true);
  assert.deepEqual(r.segments, [{ kind: "same", text: "I want a new bike." }]);
}

{
  const r = diffEnglish("I like cats", "I love cats");
  assert.equal(r.exactMatch, false);
  assert.deepEqual(r.segments, [
    { kind: "same", text: "I" },
    { kind: "del", text: "like" },
    { kind: "ins", text: "love" },
    { kind: "same", text: "cats" },
  ]);
}

{
  const r = diffEnglish("Don't worry.", "don't worry");
  assert.equal(r.exactMatch, true);
  assert.equal(normalizeEnglishWord("Don't."), "don't");
  assert.equal(normalizeEnglishWord("I'm"), "i'm");
}

{
  const r = diffEnglish("", "");
  assert.equal(r.exactMatch, true);
  assert.deepEqual(r.segments, []);
}

console.log("diff verification passed");
