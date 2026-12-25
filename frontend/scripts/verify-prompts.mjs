import assert from "node:assert/strict";
import { defaults, feedbackValues, renderPrompt, templateError } from "../src/prompts.ts";

globalThis.window = { location: { origin: "https://preview.example" } };
for (const [id, text] of Object.entries(defaults)) {
  assert.equal(templateError(id, text), "");
}
const batch = renderPrompt("batch");
assert.ok(batch.includes("GET https://preview.example/api/agent/context"));
assert.ok(batch.includes('POST https://preview.example/api/practice/queue with JSON matching batch_schema: { "items": [ ... ] }'));
assert.equal(renderPrompt("instructions").match(/sensei_YOUR_TOKEN/g).length, 2);
assert.equal(renderPrompt("instructions", { instructions: "{{token}} {{token}}" }, { token: "new" }), "new new");
assert.ok(templateError("batch", "{{token}}"));
assert.ok(templateError("instructions", "sensei_" + "a".repeat(43)));
assert.ok(templateError("feedback", "  "));
assert.ok(templateError("feedback", "{{typo}}"));

const card = { direction: "jp_to_en", politeness: "plain", japanese: "読む。", english: "I read." };
const feedback = renderPrompt("feedback", {}, feedbackValues(card, ""));
assert.ok(feedback.includes("My attempt:\n(I have not written an attempt yet"));
assert.ok(feedback.includes("Reference answer:\nI read.\n\nIs my answer"));
assert.ok(!feedback.includes("{{"));
const reverse = feedbackValues({ ...card, direction: "en_to_jp", grammar_name: "Verbs" }, "  {{reference}} $&  ");
assert.equal(
  renderPrompt("feedback", { feedback: "{{sentence}} | {{reference}} | {{attempt}} | {{grammar}}" }, reverse),
  "I read. | 読む。 | {{reference}} $& | Grammar point: Verbs",
);
console.log("prompt verification passed");
