import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { defaults, feedbackValues, placeholders, renderPrompt, templateError, type PromptId, type PromptTemplates } from "./prompts";
import type { Settings } from "./types";

const prompts: { id: PromptId; title: string; hint: string }[] = [
  { id: "batch", title: "Generate sentences", hint: "Copy Agent Prompt in Settings and the empty practice pool" },
  { id: "instructions", title: "Agent instructions", hint: "Copy agent instructions under Agent API Tokens" },
  { id: "feedback", title: "Translation feedback", hint: "Copy for LLM on a practice card" },
];

const sample = feedbackValues({
  direction: "jp_to_en", politeness: "polite", japanese: "本を読んでいます。",
  english: "I am reading a book.", grammar_name: "Ongoing action", grammar_pattern: "〜ている",
}, "I read a book.");

function TemplateField({ id, title, hint, value, onChange }: {
  id: PromptId;
  title: string;
  hint: string;
  value: string;
  onChange: (text: string) => void;
}) {
  const input = useRef<HTMLTextAreaElement>(null);
  const error = templateError(id, value);

  function insert(key: string) {
    const field = input.current!;
    field.setRangeText(`{{${key}}}`, field.selectionStart, field.selectionEnd, "end");
    field.focus();
    onChange(field.value);
  }

  return (
    <details className="settings-card prompt-field">
      <summary>
        {title}
        <small className="muted">{hint}</small>
      </summary>
      <div className="stack">
        <textarea
          ref={input}
          aria-label={title}
          aria-invalid={!!error}
          rows={10}
          value={value}
          onChange={(e) => onChange(e.target.value)}
        />
        {error && <span role="alert">{error}</span>}
        <small className="muted">Tap to insert a placeholder. Sensei fills it in when you copy.</small>
        <div className="row">
          {placeholders[id].map((key) => (
            <button key={key} className="btn quiet" onClick={() => insert(key)}>{`{{${key}}}`}</button>
          ))}
        </div>
        {id === "instructions" && (
          <small className="muted">
            Use {"{{token}}"} instead of pasting a secret. It uses the new token while visible, otherwise sensei_YOUR_TOKEN.
          </small>
        )}
        <details>
          <summary>{id === "feedback" ? "Preview with a sample card" : "Preview"}</summary>
          <div className="prompt-preview">{renderPrompt(id, { [id]: value }, id === "feedback" ? sample : {})}</div>
        </details>
        <button className="btn quiet" disabled={value === defaults[id]} onClick={() => onChange(defaults[id])}>
          Restore default
        </button>
      </div>
    </details>
  );
}

export function PromptEditor({ templates, onSaved }: {
  templates: PromptTemplates;
  onSaved: (settings: Settings) => void;
}) {
  const [open, setOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (open) dialog.current?.showModal();
  }, [open]);
  const [draft, setDraft] = useState<PromptTemplates>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);

  const changed = prompts.some(({ id }) => draft[id] !== templates[id]);
  const invalid = prompts.find(({ id }) => templateError(id, draft[id] ?? defaults[id]));

  function edit(id: PromptId, value: string) {
    const next = { ...draft, [id]: value };
    if (value === defaults[id]) delete next[id];
    setDraft(next);
    setError("");
  }

  async function save() {
    setSaving(true);
    try {
      onSaved(await api.put<Settings>("/api/settings", { prompt_templates: draft }));
      dialog.current?.close();
      setSaved(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save prompts.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <button className="btn quiet" onClick={() => {
        setDraft(templates);
        setError("");
        setSaved(false);
        setOpen(true);
      }}>Edit agent prompts</button>
      {saved && <div role="status" className="banner ok">Prompts saved.</div>}
      <dialog className="prompt-editor" ref={dialog} aria-labelledby="prompt-heading"
        onClose={() => setOpen(false)}
        onCancel={(event) => { if (saving) event.preventDefault(); }}>
        <fieldset className="stack" disabled={saving}>
          <h2 className="section-title" id="prompt-heading">Agent prompts</h2>
          {open && prompts.map((prompt) => (
            <TemplateField key={prompt.id} {...prompt} value={draft[prompt.id] ?? defaults[prompt.id]}
              onChange={(value) => edit(prompt.id, value)} />
          ))}
        </fieldset>
        <footer>
          {invalid && <small>Check {invalid.title} before saving.</small>}
          {error && <div role="alert">{error}</div>}
          <div className="spread">
            <button className="btn quiet" disabled={saving} onClick={() => dialog.current?.close()}>Cancel</button>
            <button className="btn primary" disabled={!changed || !!invalid || saving} onClick={save}>
              {saving ? "Saving…" : "Save prompts"}
            </button>
          </div>
        </footer>
      </dialog>
    </>
  );
}
