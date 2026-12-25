import type { PracticeCard } from "./types";

export const defaults = {
  batch: `You are helping me practice Japanese with the Sensei app.
1. GET {{base_url}}/api/agent/context and read vocabulary, active grammar, settings, review_stats, weak_spots, and batch_schema.
2. Generate 10 practice sentences that reuse my known words, follow the current direction/politeness settings, introduce 1-2 natural new words, and focus on weak_spots (grammar, direction, and politeness with high Difficult rates).
3. POST {{base_url}}/api/practice/queue with JSON matching batch_schema: { "items": [ ... ] }.
Every content word in a sentence that is not already in the user's vocabulary must be declared in new_words with surface, reading, meaning, part_of_speech, dict_form, and dict_reading, and marked with "is_new": true in tokens.
The API validates that all kanji in each sentence appear in either the user's vocabulary or new_words.
Send Authorization: Bearer <personal Sensei token> or X-API-Key: <personal Sensei token>. Generate the token in Settings.`,
  instructions: `You are helping me practice Japanese with the Sensei app.
Base URL: {{base_url}}
Authorization: Bearer {{token}}
or X-API-Key: {{token}}
1. GET {{base_url}}/api/agent/context — read vocabulary, active grammar, settings, review_stats, and weak_spots.
Prefer generating sentences that target weak_spots (hardest grammar points, directions, and politeness styles with high Difficult rates).
2. POST {{base_url}}/api/practice/queue with JSON { "items": [ ... ] }
3. POST {{base_url}}/api/agent/words to add pre-filled vocabulary
Declare every content word in each sentence that is not already in the user's vocabulary in new_words (surface, reading, meaning, part_of_speech, dict_form, dict_reading) and mark matching tokens with "is_new": true.
The API validates that every kanji in each sentence appears in either the user's vocabulary or new_words.`,
  feedback: `I'm practicing Japanese. Please review this practice card.

Direction: {{direction}}

Politeness: {{politeness}}

Prompt sentence:
{{sentence}}

My attempt:
{{attempt}}

Reference answer:
{{reference}}

{{grammar}}

Is my answer natural and accurate? Explain any mistakes or nuance differences concisely.`,
};

export type PromptId = keyof typeof defaults;
export type PromptTemplates = Partial<Record<PromptId, string>>;

export const placeholders = {
  batch: ["base_url"],
  instructions: ["base_url", "token"],
  feedback: ["direction", "politeness", "sentence", "attempt", "reference", "grammar", "japanese", "english"],
};

export function feedbackValues(
  card: Pick<PracticeCard, "direction" | "politeness" | "english" | "japanese" | "grammar_name" | "grammar_pattern">,
  attempt: string,
) {
  const fromJapanese = card.direction === "jp_to_en";
  const grammar = [card.grammar_name, card.grammar_pattern].filter(Boolean).join(" · ");
  return {
    direction: fromJapanese ? "Japanese → English" : "English → Japanese",
    politeness: card.politeness,
    sentence: fromJapanese ? card.japanese : card.english,
    reference: fromJapanese ? card.english : card.japanese,
    attempt: attempt.trim() || "(I have not written an attempt yet — please explain the sentence and its translation.)",
    grammar: grammar ? `Grammar point: ${grammar}` : "",
    japanese: card.japanese,
    english: card.english,
  };
}

export function renderPrompt(
  id: PromptId,
  templates: PromptTemplates = {},
  values: Record<string, string> = {},
): string {
  let template = templates[id] ?? defaults[id];
  if (id === "feedback" && !values.grammar) {
    template = template.replace(/^{{grammar}}\n\n/gm, "");
  }
  // One pass keeps text from the practice card or the learner's answer literal.
  return template.replace(/{{(\w+)}}/g, (match, key: string) => {
    if (!placeholders[id].includes(key)) return match;
    if (key === "base_url") return window.location.origin;
    if (key === "token") return values.token || "sensei_YOUR_TOKEN";
    return values[key] ?? "";
  });
}

export function templateError(id: PromptId, text: string): string {
  if (!text.trim()) return "Enter a prompt or restore the default.";
  if (Array.from(text).length > 12000) return "Keep the prompt under 12,001 characters.";
  if (/sensei_[\w-]{43}/.test(text)) return "Remove the personal API token before saving.";
  for (const [match, key] of text.matchAll(/{{([^{}]*)}}/g)) {
    if (!placeholders[id].includes(key)) return `Unknown placeholder ${match}. Use the buttons below.`;
  }
  return "";
}
