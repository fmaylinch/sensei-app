import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { authClient, authEnabled, clearCachedToken } from "./auth";
import { AuthScreen } from "./AuthScreen";
import { copyText } from "./clipboard";
import { diffEnglish, diffJapanese, type DiffResult, type DiffSegment } from "./diff";
import { JapaneseSentence } from "./JapaneseSentence";
import type {
  ApiToken,
  ApiTokenCreated,
  DirectionMode,
  GenerationMode,
  GrammarPoint,
  PolitenessStyle,
  PracticeCard,
  PracticeStats,
  QueueWriteResult,
  RateResult,
  Rating,
  SessionUser,
  Settings,
  Tab,
  Token,
  Word,
  WordImportResult,
} from "./types";

function queueItemIdFromCard(card: PracticeCard): number | null {
  const match = /^queue-(\d+)$/.exec(card.id);
  if (!match) return null;
  return Number(match[1]);
}

function AnswerComparison({
  attempt,
  reference,
  language,
}: {
  attempt: string;
  reference: string;
  language: "ja" | "en";
}) {
  const result: DiffResult =
    language === "ja" ? diffJapanese(attempt, reference) : diffEnglish(attempt, reference);

  return (
    <div className="answer-comparison">
      <div className="answer-comparison-header">
        <span className="caption">Your answer vs. reference</span>
        {result.exactMatch && <span className="badge ok">Exact match</span>}
      </div>
      {!result.exactMatch && result.segments.length > 0 && (
        <p
          className={`answer-diff${language === "ja" ? " answer-diff-ja" : " answer-diff-en"}`}
          lang={language}
        >
          {result.segments.map((segment, index) => (
            <DiffSegmentSpan key={`${segment.kind}-${index}`} segment={segment} spaced={language === "en" && index > 0} />
          ))}
        </p>
      )}
    </div>
  );
}

function DiffSegmentSpan({ segment, spaced }: { segment: DiffSegment; spaced: boolean }) {
  return (
    <>
      {spaced ? " " : null}
      <span className={`diff-seg diff-${segment.kind}`}>{segment.text}</span>
    </>
  );
}

function buildFeedbackPrompt(card: PracticeCard, attempt: string): string {
  const directionLabel =
    card.direction === "jp_to_en" ? "Japanese → English" : "English → Japanese";
  const politenessLabel = card.politeness === "polite" ? "polite" : "plain";
  const promptSentence = card.direction === "jp_to_en" ? card.japanese : card.english;
  const referenceAnswer = card.direction === "jp_to_en" ? card.english : card.japanese;
  const trimmed = attempt.trim();
  const attemptBlock = trimmed
    ? `My attempt:\n${trimmed}`
    : "My attempt:\n(I have not written an attempt yet — please explain the sentence and its translation.)";
  const grammarBlock =
    card.grammar_name || card.grammar_pattern
      ? `Grammar point: ${[card.grammar_name, card.grammar_pattern].filter(Boolean).join(" · ")}`
      : null;

  return [
    "I'm practicing Japanese. Please review this practice card.",
    `Direction: ${directionLabel}`,
    `Politeness: ${politenessLabel}`,
    `Prompt sentence:\n${promptSentence}`,
    attemptBlock,
    `Reference answer:\n${referenceAnswer}`,
    grammarBlock,
    "Is my answer natural and accurate? Explain any mistakes or nuance differences concisely.",
  ]
    .filter((line): line is string => Boolean(line))
    .join("\n\n");
}

const TABS: { id: Tab; label: string }[] = [
  { id: "practice", label: "Practice" },
  { id: "words", label: "Words" },
  { id: "grammar", label: "Grammar" },
  { id: "stats", label: "Stats" },
  { id: "settings", label: "Settings" },
];

const RATING_OPTIONS: { id: Rating; label: string }[] = [
  { id: "difficult", label: "Difficult" },
  { id: "okay", label: "Okay" },
  { id: "easy", label: "Easy" },
];

function newWordRangeValue(min: number, max: number): string {
  if (min === 0 && max === 0) return "0";
  if (min === 1 && max === 1) return "1";
  if (min === 1 && max === 2) return "1-2";
  if (min === 2 && max === 2) return "2";
  if (min === 3 && max === 3) return "3";
  return `${min}-${max}`;
}

function parseNewWordRange(value: string): { new_words_min: number; new_words_max: number } {
  if (value === "0") return { new_words_min: 0, new_words_max: 0 };
  if (value === "1") return { new_words_min: 1, new_words_max: 1 };
  if (value === "1-2") return { new_words_min: 1, new_words_max: 2 };
  if (value === "2") return { new_words_min: 2, new_words_max: 2 };
  if (value === "3") return { new_words_min: 3, new_words_max: 3 };
  return { new_words_min: 1, new_words_max: 2 };
}

const KANJI_RE = /[\u4e00-\u9fff\u3400-\u4dbf]/g;

function extractKanji(text: string): string[] {
  const seen = new Set<string>();
  const ordered: string[] = [];
  for (const char of text.match(KANJI_RE) ?? []) {
    if (seen.has(char)) continue;
    seen.add(char);
    ordered.push(char);
  }
  return ordered;
}

function kanjiChars(...texts: Array<string | null | undefined>): Set<string> {
  const chars = new Set<string>();
  for (const text of texts) {
    if (!text) continue;
    for (const char of text.match(KANJI_RE) ?? []) {
      chars.add(char);
    }
  }
  return chars;
}

function undeclaredKanjiInCard(card: PracticeCard, words: Word[]): string[] {
  const sentenceKanji = extractKanji(card.japanese);
  if (sentenceKanji.length === 0) return [];

  const allowed = kanjiChars(...words.map((word) => word.surface));
  for (const word of card.new_words) {
    for (const char of kanjiChars(word.surface, word.dict_form)) {
      allowed.add(char);
    }
  }
  for (const token of card.tokens) {
    if (!token.is_new) continue;
    for (const char of kanjiChars(token.surface, token.dict_form)) {
      allowed.add(char);
    }
  }
  return sentenceKanji.filter((char) => !allowed.has(char));
}

export default function App() {
  if (!authEnabled || !authClient) {
    return <SenseiApp user={null} onSignOut={null} />;
  }
  return <AuthenticatedApp />;
}

function AuthenticatedApp() {
  const session = authClient!.useSession();
  const user = session.data?.user ?? null;

  const signOut = async () => {
    clearCachedToken();
    await authClient!.signOut();
  };

  if (session.isPending) {
    return (
      <div className="auth-shell">
        <div className="auth-card">
          <p className="muted">Checking your session…</p>
        </div>
      </div>
    );
  }

  if (!user) {
    return <AuthScreen />;
  }

  return <SenseiApp user={user} onSignOut={signOut} />;
}

type BootState = "loading" | "ready" | "error";

function SenseiApp({
  user,
  onSignOut,
}: {
  user: SessionUser | null;
  onSignOut: (() => Promise<void>) | null;
}) {
  const [tab, setTab] = useState<Tab>("practice");
  const [words, setWords] = useState<Word[]>([]);
  const [grammar, setGrammar] = useState<GrammarPoint[]>([]);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [error, setError] = useState<string>("");
  const [bootState, setBootState] = useState<BootState>("loading");
  const [bootNonce, setBootNonce] = useState(0);
  const [busy, setBusy] = useState(false);
  const [practiceCard, setPracticeCard] = useState<PracticeCard | null>(null);
  const [practiceRevealed, setPracticeRevealed] = useState(false);
  const [practiceSelected, setPracticeSelected] = useState<Token | null>(null);
  const [addedKeys, setAddedKeys] = useState<Set<string>>(new Set());

  const refreshWords = useCallback(async (query = "") => {
    const path = query ? `/api/words?q=${encodeURIComponent(query)}` : "/api/words";
    setWords(await api.get<Word[]>(path));
  }, []);

  const refreshGrammar = useCallback(async () => {
    setGrammar(await api.get<GrammarPoint[]>("/api/grammar"));
  }, []);

  const refreshSettings = useCallback(async () => {
    setSettings(await api.get<Settings>("/api/settings"));
  }, []);

  useEffect(() => {
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;

    const loadBootstrap = async (attempt: number) => {
      setBootState("loading");
      setError("");
      try {
        await Promise.all([refreshWords(), refreshGrammar(), refreshSettings()]);
        if (!cancelled) {
          setBootState("ready");
        }
      } catch (err) {
        if (cancelled) return;
        // One brief automatic retry covers transient Vercel cold-start failures.
        if (attempt === 0) {
          retryTimer = setTimeout(() => {
            void loadBootstrap(1);
          }, 750);
          return;
        }
        setError(err instanceof Error ? err.message : "Could not load your data");
        setBootState("error");
      }
    };

    void loadBootstrap(0);
    return () => {
      cancelled = true;
      if (retryTimer) clearTimeout(retryTimer);
    };
  }, [bootNonce, refreshGrammar, refreshSettings, refreshWords]);

  const knownSurfaces = useMemo(() => new Set(words.map((word) => word.surface)), [words]);
  const activeGrammarCount = grammar.filter((point) => point.active).length;
  const dataReady = bootState === "ready";

  return (
    <div className="app-shell">
      <header className="brand">
        <h1>Sensei</h1>
        {tab === "practice" && settings && settings.queue_count > 0 && (
          <div className="badge accent brand-badge">
            {settings.queue_count} sentence{settings.queue_count === 1 ? "" : "s"} in pool
          </div>
        )}
      </header>

      {error && bootState !== "error" && <div className="banner">{error}</div>}

      {bootState === "loading" && (
        <div className="panel empty stack">
          <p>Loading your vocabulary…</p>
        </div>
      )}

      {bootState === "error" && (
        <div className="panel empty stack">
          <p>Could not load your words and settings.</p>
          <p className="muted">{error || "Please try again."}</p>
          <button className="btn primary" onClick={() => setBootNonce((value) => value + 1)}>
            Retry
          </button>
        </div>
      )}

      {dataReady && tab === "practice" && (
        <PracticeScreen
          words={words}
          knownSurfaces={knownSurfaces}
          settings={settings}
          busy={busy}
          setBusy={setBusy}
          setError={setError}
          card={practiceCard}
          setCard={setPracticeCard}
          revealed={practiceRevealed}
          setRevealed={setPracticeRevealed}
          selected={practiceSelected}
          setSelected={setPracticeSelected}
          addedKeys={addedKeys}
          setAddedKeys={setAddedKeys}
          onWordsChanged={() => refreshWords()}
          onNeedWords={() => setTab("words")}
          refreshSettings={refreshSettings}
        />
      )}
      {dataReady && tab === "words" && (
        <WordsScreen
          words={words}
          busy={busy}
          setBusy={setBusy}
          setError={setError}
          refreshWords={refreshWords}
          refreshGrammar={refreshGrammar}
        />
      )}
      {dataReady && tab === "grammar" && (
        <GrammarScreen
          grammar={grammar}
          busy={busy}
          setBusy={setBusy}
          setError={setError}
          refreshGrammar={refreshGrammar}
        />
      )}
      {dataReady && tab === "stats" && <StatsScreen setError={setError} active={tab === "stats"} />}
      {dataReady && tab === "settings" && settings && (
        <SettingsScreen
          settings={settings}
          setSettings={setSettings}
          setError={setError}
          refreshSettings={refreshSettings}
          user={user}
          onSignOut={onSignOut}
        />
      )}

      <nav className="bottom-nav" aria-label="Main">
        {TABS.map((item) => (
          <button
            key={item.id}
            className={tab === item.id ? "active" : ""}
            onClick={() => setTab(item.id)}
            disabled={!dataReady}
          >
            {item.label}
            {item.id === "words" && <small>{dataReady ? words.length : "—"}</small>}
            {item.id === "grammar" && (
              <small>{dataReady ? `${activeGrammarCount} active` : "—"}</small>
            )}
          </button>
        ))}
      </nav>
    </div>
  );
}

function PracticeScreen({
  words,
  knownSurfaces,
  settings,
  busy,
  setBusy,
  setError,
  card,
  setCard,
  revealed,
  setRevealed,
  selected,
  setSelected,
  addedKeys,
  setAddedKeys,
  onWordsChanged,
  onNeedWords,
  refreshSettings,
}: {
  words: Word[];
  knownSurfaces: Set<string>;
  settings: Settings | null;
  busy: boolean;
  setBusy: (value: boolean) => void;
  setError: (value: string) => void;
  card: PracticeCard | null;
  setCard: (value: PracticeCard | null) => void;
  revealed: boolean;
  setRevealed: (value: boolean | ((current: boolean) => boolean)) => void;
  selected: Token | null;
  setSelected: (value: Token | null) => void;
  addedKeys: Set<string>;
  setAddedKeys: (value: Set<string> | ((current: Set<string>) => Set<string>)) => void;
  onWordsChanged: () => Promise<void>;
  onNeedWords: () => void;
  refreshSettings: () => Promise<void>;
}) {
  const [showFurigana, setShowFurigana] = useState(true);
  const [showPoliteness, setShowPoliteness] = useState(true);
  const [showGrammarHint, setShowGrammarHint] = useState(false);
  const [answerAttempt, setAnswerAttempt] = useState("");
  const [copiedFeedback, setCopiedFeedback] = useState(false);
  const [selectedRating, setSelectedRating] = useState<Rating | null>(null);
  const [suggestRetire, setSuggestRetire] = useState(false);
  const [ratingBusy, setRatingBusy] = useState(false);

  useEffect(() => {
    if (!settings) return;
    setShowFurigana(settings.furigana_default);
    setShowPoliteness(settings.politeness_hint_default);
    setShowGrammarHint(settings.grammar_hint_default);
  }, [settings]);

  useEffect(() => {
    if (!copiedFeedback) return;
    const timer = window.setTimeout(() => setCopiedFeedback(false), 2000);
    return () => window.clearTimeout(timer);
  }, [copiedFeedback]);

  const resetCardExtras = () => {
    setSelected(null);
    setAnswerAttempt("");
    setCopiedFeedback(false);
    setSelectedRating(null);
    setSuggestRetire(false);
  };

  const loadNext = async (excludeId?: number | null) => {
    setBusy(true);
    setError("");
    try {
      const exclude = excludeId ?? (card ? queueItemIdFromCard(card) : null);
      const path =
        exclude !== null
          ? `/api/practice/next?exclude_id=${exclude}`
          : "/api/practice/next";
      const next = await api.post<PracticeCard>(path);
      setCard(next);
      setRevealed(false);
      resetCardExtras();
      setSuggestRetire(Boolean(next.suggest_retire));
      await refreshSettings();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not generate a sentence");
      await refreshSettings().catch(() => undefined);
    } finally {
      setBusy(false);
    }
  };

  const rateCard = async (rating: Rating) => {
    if (!card) return;
    const queueId = queueItemIdFromCard(card);
    if (queueId === null) return;
    setRatingBusy(true);
    setError("");
    try {
      const result = await api.post<RateResult>("/api/practice/rate", {
        queue_item_id: queueId,
        rating,
      });
      setSelectedRating(result.rating);
      setSuggestRetire(result.suggest_retire);
      setCard({
        ...card,
        last_rating: result.last_rating,
        easy_streak: result.easy_streak,
        review_count: result.review_count,
        next_review_at: result.next_review_at,
        suggest_retire: result.suggest_retire,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save rating");
    } finally {
      setRatingBusy(false);
    }
  };

  const copyFeedbackPrompt = async () => {
    if (!card) return;
    setError("");
    const ok = await copyText(buildFeedbackPrompt(card, answerAttempt));
    if (ok) {
      setCopiedFeedback(true);
    } else {
      setError("Clipboard unavailable. Copy the prompt manually.");
    }
  };

  const deleteCurrentSentence = async () => {
    if (!card) return;
    setError("");
    const queueId = queueItemIdFromCard(card);
    if (queueId !== null) {
      setBusy(true);
      try {
        await api.delete(`/api/practice/queue/${queueId}`);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not delete sentence");
        setBusy(false);
        await refreshSettings().catch(() => undefined);
        return;
      }
    }
    await loadNext();
  };

  const addNewWord = async (token: Token) => {
    const surface = token.dict_form || token.surface;
    setBusy(true);
    setError("");
    try {
      await api.post("/api/words", {
        surface,
        reading: token.dict_reading || token.reading || "",
        meaning: token.meaning || "Added from sentence",
        pos: token.pos || "Word",
      });
      setAddedKeys((prev) => new Set(prev).add(surface));
      await onWordsChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add word");
    } finally {
      setBusy(false);
    }
  };

  const japaneseVisible =
    card && (card.direction === "jp_to_en" || revealed);
  const undeclaredKanji =
    japaneseVisible && card ? undeclaredKanjiInCard(card, words) : [];

  return (
    <section className="stack practice-screen">
      {!card &&
        settings &&
        settings.queue_count === 0 &&
        (settings.generation_mode === "queue_only" || !settings.llm_configured) && (
          <div className="panel empty stack">
            <p>
              The practice pool is empty
              {settings.generation_mode === "queue_only" ? "" : " and no LLM API key is configured"}.
              Import a JSON batch or copy the agent prompt to generate sentences elsewhere.
            </p>
            <ImportBatchPanel setError={setError} refreshSettings={refreshSettings} />
          </div>
        )}

      <div className="toggle-chips" role="group" aria-label="Practice display options">
        <label className={`toggle-chip${showFurigana ? " active" : ""}`}>
          <input type="checkbox" checked={showFurigana} onChange={(e) => setShowFurigana(e.target.checked)} />
          Furigana
        </label>
        <label className={`toggle-chip${showPoliteness ? " active" : ""}`}>
          <input type="checkbox" checked={showPoliteness} onChange={(e) => setShowPoliteness(e.target.checked)} />
          Politeness
        </label>
        <label className={`toggle-chip${showGrammarHint ? " active" : ""}`}>
          <input type="checkbox" checked={showGrammarHint} onChange={(e) => setShowGrammarHint(e.target.checked)} />
          Grammar
        </label>
      </div>

      {words.length === 0 ? (
        <div className="panel empty stack">
          <p>Add a few words, or load the sample list, then generate your first sentence.</p>
          <button className="btn primary" onClick={onNeedWords}>
            Go to Words
          </button>
        </div>
      ) : (
        <div className="sentence-card">
          {!card ? (
            <div className="empty stack">
              <p>Ready when you are. The next sentence will favor words you have not practiced recently.</p>
              <button className="btn primary" disabled={busy} onClick={() => loadNext()}>
                {busy ? "Loading…" : "Start practice"}
              </button>
            </div>
          ) : (
            <>
              <div className="spread">
                <span className="caption">
                  {card.direction === "jp_to_en" ? "Japanese → English" : "English → Japanese"}
                </span>
                <div className="row">
                  {showPoliteness && (
                    <span className={`badge ${card.politeness === "polite" ? "accent" : ""}`}>
                      {card.politeness === "polite" ? "Polite" : "Plain"}
                    </span>
                  )}
                  {showGrammarHint && card.grammar_name && <span className="badge">{card.grammar_name}</span>}
                </div>
              </div>

              {card.direction === "jp_to_en" ? (
                <JapaneseSentence japanese={card.japanese} tokens={card.tokens} showFurigana={showFurigana} />
              ) : (
                <p className="english-prompt">{card.english}</p>
              )}

              <label className="field answer-field">
                Your answer
                <textarea
                  value={answerAttempt}
                  onChange={(e) => setAnswerAttempt(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key !== "Enter" || !(e.metaKey || e.ctrlKey)) return;
                    if (e.nativeEvent.isComposing || e.keyCode === 229) return;
                    e.preventDefault();
                    setRevealed(true);
                  }}
                  placeholder={
                    card.direction === "jp_to_en"
                      ? "Type your English translation…"
                      : "Type your Japanese translation…"
                  }
                  rows={2}
                  lang={card.direction === "en_to_jp" ? "ja" : "en"}
                  autoComplete="off"
                  autoCorrect="off"
                  spellCheck={card.direction === "jp_to_en"}
                />
                <span className="caption answer-hint">Optional · ⌘/Ctrl+Enter to reveal</span>
              </label>

              <div className="practice-actions">
                <div className="spread">
                  <button className="btn primary" onClick={() => setRevealed(!revealed)}>
                    {revealed ? "Hide translation" : "Reveal translation"}
                  </button>
                  <button className="btn quiet" disabled={busy} onClick={() => loadNext()}>
                    {busy ? "Loading…" : "Next sentence"}
                  </button>
                </div>
                <div className="practice-secondary">
                  <button
                    className={`btn quiet ${copiedFeedback ? "copied" : ""}`}
                    disabled={busy}
                    onClick={copyFeedbackPrompt}
                  >
                    {copiedFeedback ? "Copied!" : "Copy for LLM"}
                  </button>
                </div>
              </div>

              {revealed && (
                <div className="reveal">
                  <span className="caption">
                    {card.direction === "jp_to_en" ? "Reference translation" : "Reference Japanese"}
                  </span>
                  {card.direction === "jp_to_en" ? (
                    <p className="english-prompt">{card.english}</p>
                  ) : (
                    <JapaneseSentence japanese={card.japanese} tokens={card.tokens} showFurigana={showFurigana} />
                  )}
                  {answerAttempt.trim().length > 0 && (
                    <AnswerComparison
                      attempt={answerAttempt}
                      reference={card.direction === "jp_to_en" ? card.english : card.japanese}
                      language={card.direction === "jp_to_en" ? "en" : "ja"}
                    />
                  )}
                  {card.grammar_name && (
                    <p className="muted">
                      Grammar practiced: <strong>{card.grammar_name}</strong>
                      {card.grammar_pattern ? ` (${card.grammar_pattern})` : ""}
                    </p>
                  )}
                  {card.note && <p className="muted">{card.note}</p>}

                  {queueItemIdFromCard(card) !== null && (
                    <div className="rating-block">
                      <span className="caption">How was this sentence?</span>
                      <div className="rating-row" role="group" aria-label="Card difficulty rating">
                        {RATING_OPTIONS.map((option) => (
                          <button
                            key={option.id}
                            type="button"
                            className={`rating-btn ${option.id}${selectedRating === option.id ? " selected" : ""}`}
                            disabled={busy || ratingBusy}
                            onClick={() => rateCard(option.id)}
                          >
                            {option.label}
                          </button>
                        ))}
                      </div>
                      {selectedRating && (
                        <p className="caption rating-saved">
                          Saved as {selectedRating}. Tap Next when you are ready.
                        </p>
                      )}
                      {suggestRetire && (
                        <div className="retire-nudge">
                          <p>Several Easy ratings in a row — retire it to keep the pool fresh?</p>
                          <button
                            className="btn quiet"
                            disabled={busy || ratingBusy}
                            onClick={deleteCurrentSentence}
                          >
                            Retire card
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}

              {japaneseVisible && undeclaredKanji.length > 0 && (
                <div className="banner warn kanji-warning" role="status">
                  Undeclared kanji: {undeclaredKanji.join(", ")} — not in your word list or New words
                </div>
              )}

              {japaneseVisible && card.new_words.length > 0 && (
                <div className="new-words">
                  <span className="caption">New words</span>
                  {card.new_words.map((token) => {
                    const key = token.dict_form || token.surface;
                    const known = knownSurfaces.has(key) || addedKeys.has(key);
                    return (
                      <button
                        key={key}
                        className={`pill ${selected?.surface === token.surface ? "active" : ""}`}
                        onClick={() => setSelected(selected?.surface === token.surface ? null : token)}
                      >
                        {known ? `${key} ✓` : key}
                      </button>
                    );
                  })}
                </div>
              )}

              {selected && (
                <div className="detail-card">
                  <div>
                    <strong lang="ja">
                      {selected.dict_form || selected.surface}{" "}
                      <span className="muted">({selected.dict_reading || selected.reading})</span>
                    </strong>
                    <div className="muted">
                      {selected.meaning} · {selected.pos}
                    </div>
                  </div>
                  {knownSurfaces.has(selected.dict_form || selected.surface) ||
                  addedKeys.has(selected.dict_form || selected.surface) ? (
                    <span className="badge ok">Added</span>
                  ) : (
                    <button className="btn primary" disabled={busy} onClick={() => addNewWord(selected)}>
                      + Add to word list
                    </button>
                  )}
                </div>
              )}

              <div className="practice-danger">
                <button className="btn quiet danger" disabled={busy} onClick={deleteCurrentSentence}>
                  Delete sentence
                </button>
              </div>
            </>
          )}
        </div>
      )}
    </section>
  );
}

function formatRate(rate: number): string {
  return `${Math.round(rate * 100)}%`;
}

function StatsScreen({ setError, active }: { setError: (value: string) => void; active: boolean }) {
  const [stats, setStats] = useState<PracticeStats | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    const load = async () => {
      setLoading(true);
      try {
        const next = await api.get<PracticeStats>("/api/practice/stats");
        if (!cancelled) {
          setStats(next);
          setError("");
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Could not load stats");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [active, setError]);

  if (loading && !stats) {
    return (
      <section className="stack">
        <p className="muted">Loading stats…</p>
      </section>
    );
  }

  if (!stats) {
    return (
      <section className="stack">
        <p className="muted">No review stats yet. Rate a few practice cards to see progress here.</p>
      </section>
    );
  }

  return (
    <section className="stack stats-screen">
      <div className="stats-summary">
        <div className="stat-tile">
          <strong>{stats.reviews_today}</strong>
          <span>Today</span>
        </div>
        <div className="stat-tile">
          <strong>{stats.reviews_last_7_days}</strong>
          <span>Last 7 days</span>
        </div>
        <div className="stat-tile">
          <strong>{stats.reviews_all_time}</strong>
          <span>All time</span>
        </div>
      </div>

      <div className="panel stack">
        <h3 className="section-title">Ratings</h3>
        <div className="rating-breakdown">
          <span className="rating-chip difficult">Difficult {stats.ratings.difficult}</span>
          <span className="rating-chip okay">Okay {stats.ratings.okay}</span>
          <span className="rating-chip easy">Easy {stats.ratings.easy}</span>
        </div>
        <p className="muted">
          Pool {stats.pool_count} · Due now {stats.due_count}
        </p>
      </div>

      <div className="panel stack">
        <h3 className="section-title">By direction</h3>
        {stats.by_direction.map((bucket) => (
          <div className="stats-row" key={bucket.key}>
            <div>
              <strong>{bucket.label}</strong>
              <div className="muted">{bucket.reviews} reviews</div>
            </div>
            <div className="stats-row-meta">
              <span>D {bucket.difficult}</span>
              <span>O {bucket.okay}</span>
              <span>E {bucket.easy}</span>
              <span className="badge">{formatRate(bucket.difficult_rate)} hard</span>
            </div>
          </div>
        ))}
      </div>

      <div className="panel stack">
        <h3 className="section-title">By politeness</h3>
        {stats.by_politeness.map((bucket) => (
          <div className="stats-row" key={bucket.key}>
            <div>
              <strong>{bucket.label}</strong>
              <div className="muted">{bucket.reviews} reviews</div>
            </div>
            <div className="stats-row-meta">
              <span>D {bucket.difficult}</span>
              <span>O {bucket.okay}</span>
              <span>E {bucket.easy}</span>
              <span className="badge">{formatRate(bucket.difficult_rate)} hard</span>
            </div>
          </div>
        ))}
      </div>

      <div className="panel stack">
        <h3 className="section-title">Grammar weak spots</h3>
        {stats.by_grammar.length === 0 ? (
          <p className="muted">No grammar-tagged reviews yet.</p>
        ) : (
          stats.by_grammar.map((bucket) => (
            <div className="stats-row" key={bucket.key}>
              <div>
                <strong>{bucket.label}</strong>
                <div className="muted">{bucket.reviews} reviews</div>
              </div>
              <div className="stats-row-meta">
                <span>D {bucket.difficult}</span>
                <span>O {bucket.okay}</span>
                <span>E {bucket.easy}</span>
                <span className="badge">{formatRate(bucket.difficult_rate)} hard</span>
              </div>
            </div>
          ))
        )}
      </div>
    </section>
  );
}

function WordsScreen({
  words,
  busy,
  setBusy,
  setError,
  refreshWords,
  refreshGrammar,
}: {
  words: Word[];
  busy: boolean;
  setBusy: (value: boolean) => void;
  setError: (value: string) => void;
  refreshWords: (query?: string) => Promise<void>;
  refreshGrammar: () => Promise<void>;
}) {
  const [paste, setPaste] = useState("");
  const [query, setQuery] = useState("");
  const [message, setMessage] = useState("");
  const [editing, setEditing] = useState<Word | null>(null);

  const addWords = async () => {
    setBusy(true);
    setError("");
    try {
      const result = await api.post<WordImportResult>("/api/words", { text: paste });
      setMessage(result.message);
      setPaste("");
      await refreshWords(query);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add words");
    } finally {
      setBusy(false);
    }
  };

  const loadSamples = async () => {
    setBusy(true);
    setError("");
    try {
      const result = await api.post<{ message: string }>("/api/seed");
      setMessage(result.message);
      await Promise.all([refreshWords(query), refreshGrammar()]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load samples");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="stack">
      <div>
        <h2 className="section-title">Word list</h2>
        <p className="section-copy">
          Paste one or more Japanese words separated by spaces, commas, or new lines. Reading, meaning, and part of speech are filled in automatically.
        </p>
      </div>

      <div className="panel stack">
        <label className="field">
          Paste Japanese words
          <textarea
            value={paste}
            onChange={(e) => setPaste(e.target.value)}
            placeholder="e.g. 聞く, 美味しい"
          />
        </label>
        <div className="row">
          <button className="btn primary" disabled={busy || !paste.trim()} onClick={addWords}>
            {busy ? "Adding…" : "Add words"}
          </button>
          <button className="btn quiet" onClick={() => setPaste("天気 歩く 静か")}>
            Try sample: 天気 歩く 静か
          </button>
        </div>
        {message && <div className="banner ok">{message}</div>}
        <button className="btn quiet" disabled={busy} onClick={loadSamples}>
          Load sample words & grammar
        </button>
      </div>

      {words.length === 0 && (
        <div className="panel empty stack">
          <p>Your list is empty. Load a small starter set, or paste words you already know.</p>
          <button className="btn primary" disabled={busy} onClick={loadSamples}>
            Load sample words & grammar
          </button>
        </div>
      )}

      <label className="field">
        Filter saved words
        <input
          type="search"
          value={query}
          placeholder="Search kanji, kana, or English..."
          onChange={async (e) => {
            const next = e.target.value;
            setQuery(next);
            await refreshWords(next);
          }}
        />
      </label>

      {words.map((word) => (
        <article className="word-card" key={word.id}>
          {editing?.id === word.id ? (
            <WordEditor
              word={editing}
              onCancel={() => setEditing(null)}
              onSave={async (payload) => {
                await api.patch(`/api/words/${word.id}`, payload);
                setEditing(null);
                await refreshWords(query);
              }}
            />
          ) : (
            <>
              <div className="word-main">
                <div>
                  <div className="kanji" lang="ja">
                    {word.surface}
                  </div>
                  <div className="muted" lang="ja">
                    {word.reading}
                  </div>
                </div>
                <span className="badge">{word.practice_count} seen</span>
              </div>
              <p>{word.meaning}</p>
              <div className="spread">
                <span className="caption">{word.pos}</span>
                <div className="row">
                  <button className="btn quiet" onClick={() => setEditing(word)}>
                    Edit
                  </button>
                  <button
                    className="btn quiet danger"
                    onClick={async () => {
                      await api.delete(`/api/words/${word.id}`);
                      await refreshWords(query);
                    }}
                  >
                    Delete
                  </button>
                </div>
              </div>
            </>
          )}
        </article>
      ))}
    </section>
  );
}

function WordEditor({
  word,
  onCancel,
  onSave,
}: {
  word: Word;
  onCancel: () => void;
  onSave: (payload: Partial<Word>) => Promise<void>;
}) {
  const [surface, setSurface] = useState(word.surface);
  const [reading, setReading] = useState(word.reading);
  const [meaning, setMeaning] = useState(word.meaning);
  const [pos, setPos] = useState(word.pos);
  return (
    <div className="stack">
      <label className="field">
        Word
        <input value={surface} onChange={(e) => setSurface(e.target.value)} />
      </label>
      <label className="field">
        Reading
        <input value={reading} onChange={(e) => setReading(e.target.value)} />
      </label>
      <label className="field">
        Meaning
        <input value={meaning} onChange={(e) => setMeaning(e.target.value)} />
      </label>
      <label className="field">
        Part of speech
        <input value={pos} onChange={(e) => setPos(e.target.value)} />
      </label>
      <div className="row">
        <button className="btn primary" onClick={() => onSave({ surface, reading, meaning, pos })}>
          Save
        </button>
        <button className="btn quiet" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  );
}

function GrammarScreen({
  grammar,
  busy,
  setBusy,
  setError,
  refreshGrammar,
}: {
  grammar: GrammarPoint[];
  busy: boolean;
  setBusy: (value: boolean) => void;
  setError: (value: string) => void;
  refreshGrammar: () => Promise<void>;
}) {
  const [name, setName] = useState("");
  const [pattern, setPattern] = useState("");
  const [notes, setNotes] = useState("");
  const [example, setExample] = useState("");
  const [editing, setEditing] = useState<GrammarPoint | null>(null);

  const addGrammar = async () => {
    setBusy(true);
    setError("");
    try {
      await api.post("/api/grammar", { name, pattern, notes, example, active: true });
      setName("");
      setPattern("");
      setNotes("");
      setExample("");
      await refreshGrammar();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add grammar");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="stack">
      <div>
        <h2 className="section-title">Grammar list</h2>
        <p className="section-copy">
          Add grammar points you want sentences to practice. Pause any pattern to focus a session.
        </p>
      </div>

      <div className="panel stack">
        <label className="field">
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. because (から)" />
        </label>
        <label className="field">
          Pattern
          <input value={pattern} onChange={(e) => setPattern(e.target.value)} placeholder="e.g. [clause] + から" />
        </label>
        <label className="field">
          Notes
          <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Optional explanation" />
        </label>
        <label className="field">
          Example
          <input value={example} onChange={(e) => setExample(e.target.value)} placeholder="Optional example sentence" />
        </label>
        <div className="row">
          <button className="btn primary" disabled={busy || !name.trim()} onClick={addGrammar}>
            Add grammar
          </button>
          <button
            className="btn quiet"
            onClick={() => {
              setName("because (から)");
              setPattern("[clause] + から");
              setNotes("State a reason or cause");
              setExample("美味しいからよく食べます");
            }}
          >
            Try sample: because (から)
          </button>
        </div>
      </div>

      {grammar.length === 0 && (
        <div className="panel empty">
          <p>No grammar points yet. Add one above, or load samples from the Words tab.</p>
        </div>
      )}

      {grammar.map((point) => (
        <article className="grammar-card" key={point.id}>
          {editing?.id === point.id ? (
            <GrammarEditor
              point={editing}
              onCancel={() => setEditing(null)}
              onSave={async (payload) => {
                await api.patch(`/api/grammar/${point.id}`, payload);
                setEditing(null);
                await refreshGrammar();
              }}
            />
          ) : (
            <>
              <div className="spread">
                <strong>{point.name}</strong>
                <span className={`badge ${point.active ? "ok" : ""}`}>{point.active ? "Active" : "Paused"}</span>
              </div>
              <p lang="ja" className="muted">
                {point.pattern}
              </p>
              {point.notes && <p>{point.notes}</p>}
              {point.example && (
                <p lang="ja" className="muted">
                  {point.example}
                </p>
              )}
              <div className="row">
                <button
                  className="btn quiet"
                  onClick={async () => {
                    await api.patch(`/api/grammar/${point.id}`, { active: !point.active });
                    await refreshGrammar();
                  }}
                >
                  {point.active ? "Pause" : "Activate"}
                </button>
                <button className="btn quiet" onClick={() => setEditing(point)}>
                  Edit
                </button>
                <button
                  className="btn quiet danger"
                  onClick={async () => {
                    await api.delete(`/api/grammar/${point.id}`);
                    await refreshGrammar();
                  }}
                >
                  Delete
                </button>
              </div>
            </>
          )}
        </article>
      ))}
    </section>
  );
}

function GrammarEditor({
  point,
  onCancel,
  onSave,
}: {
  point: GrammarPoint;
  onCancel: () => void;
  onSave: (payload: Partial<GrammarPoint>) => Promise<void>;
}) {
  const [name, setName] = useState(point.name);
  const [pattern, setPattern] = useState(point.pattern);
  const [notes, setNotes] = useState(point.notes);
  const [example, setExample] = useState(point.example);
  return (
    <div className="stack">
      <label className="field">
        Name
        <input value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <label className="field">
        Pattern
        <input value={pattern} onChange={(e) => setPattern(e.target.value)} />
      </label>
      <label className="field">
        Notes
        <input value={notes} onChange={(e) => setNotes(e.target.value)} />
      </label>
      <label className="field">
        Example
        <input value={example} onChange={(e) => setExample(e.target.value)} />
      </label>
      <div className="row">
        <button className="btn primary" onClick={() => onSave({ name, pattern, notes, example })}>
          Save
        </button>
        <button className="btn quiet" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  );
}

function SettingsScreen({
  settings,
  setSettings,
  setError,
  refreshSettings,
  user,
  onSignOut,
}: {
  settings: Settings;
  setSettings: (value: Settings) => void;
  setError: (value: string) => void;
  refreshSettings: () => Promise<void>;
  user: SessionUser | null;
  onSignOut: (() => Promise<void>) | null;
}) {
  const save = async (patch: Partial<Settings>) => {
    setError("");
    try {
      const next = await api.put<Settings>("/api/settings", patch);
      setSettings(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save settings");
    }
  };

  return (
    <section className="stack">
      <div>
        <h2 className="section-title">Settings</h2>
        <p className="section-copy">Study defaults and the currently configured language model.</p>
      </div>

      <div className="settings-card stack">
        <label className="toggle">
          Show furigana by default
          <input
            type="checkbox"
            checked={settings.furigana_default}
            onChange={(e) => save({ furigana_default: e.target.checked })}
          />
        </label>
        <label className="toggle">
          Show politeness hint by default
          <input
            type="checkbox"
            checked={settings.politeness_hint_default}
            onChange={(e) => save({ politeness_hint_default: e.target.checked })}
          />
        </label>
        <label className="toggle">
          Show grammar hint by default
          <input
            type="checkbox"
            checked={settings.grammar_hint_default}
            onChange={(e) => save({ grammar_hint_default: e.target.checked })}
          />
        </label>

        <label className="field">
          Generation mode
          <select
            value={settings.generation_mode}
            onChange={(e) => save({ generation_mode: e.target.value as GenerationMode })}
          >
            <option value="auto">Auto · pool first, then live API</option>
            <option value="queue_only">Pool only</option>
            <option value="live_api">Live API only</option>
          </select>
        </label>

        <label className="field">
          Direction mode
          <select
            value={settings.direction_mode}
            onChange={(e) => save({ direction_mode: e.target.value as DirectionMode })}
          >
            <option value="alternating">Alternating</option>
            <option value="jp_to_en">JP → EN</option>
            <option value="en_to_jp">EN → JP</option>
          </select>
        </label>

        <label className="field">
          Politeness style
          <select
            value={settings.politeness_style}
            onChange={(e) => save({ politeness_style: e.target.value as PolitenessStyle })}
          >
            <option value="mixed">Mixed</option>
            <option value="polite">Polite</option>
            <option value="plain">Plain</option>
          </select>
        </label>

        <label className="field">
          New words per sentence
          <select
            value={newWordRangeValue(settings.new_words_min, settings.new_words_max)}
            onChange={(e) => save(parseNewWordRange(e.target.value))}
          >
            <option value="0">0 · known words only</option>
            <option value="1">1 new word</option>
            <option value="1-2">1–2 new words</option>
            <option value="2">2 new words</option>
            <option value="3">3 new words</option>
          </select>
        </label>

        <label className="field">
          Configured LLM model
          <input value={settings.llm_model} readOnly />
        </label>
        <label className="field">
          Optional model override
          <input
            defaultValue={settings.llm_model_override ?? ""}
            placeholder="e.g. openai:gpt-4o or anthropic:claude-3-5-haiku"
            onBlur={(e) => save({ llm_model_override: e.target.value })}
          />
        </label>
        <p className="muted">
          Effective model: {settings.effective_llm_model}. Database: {settings.database}. LLM configured:{" "}
          {settings.llm_configured ? "yes" : "no"}. Pool: {settings.queue_count}. Swap providers by changing LLM_MODEL
          and the matching API key.
        </p>
        <ImportBatchPanel setError={setError} refreshSettings={refreshSettings} />
      </div>

      <AccountPanel user={user} onSignOut={onSignOut} setError={setError} />
      <AgentTokensPanel setError={setError} />
    </section>
  );
}

function formatTimestamp(value: string | null): string {
  if (!value) return "Never";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

function AccountPanel({
  user,
  onSignOut,
  setError,
}: {
  user: SessionUser | null;
  onSignOut: (() => Promise<void>) | null;
  setError: (value: string) => void;
}) {
  if (!user && !onSignOut) {
    return (
      <div className="settings-card stack">
        <h3 className="section-title">Account</h3>
        <p className="muted">Local development mode is active because Neon Auth is not configured.</p>
      </div>
    );
  }

  return (
    <div className="settings-card stack">
      <h3 className="section-title">Account</h3>
      <p>
        Signed in as <strong>{user?.email || user?.name || "your account"}</strong>
      </p>
      {onSignOut && (
        <button
          className="btn quiet"
          onClick={async () => {
            try {
              await onSignOut();
            } catch (err) {
              setError(err instanceof Error ? err.message : "Could not sign out");
            }
          }}
        >
          Sign Out
        </button>
      )}
    </div>
  );
}

function AgentTokensPanel({ setError }: { setError: (value: string) => void }) {
  const [tokens, setTokens] = useState<ApiToken[]>([]);
  const [name, setName] = useState("Grok Bot");
  const [created, setCreated] = useState<ApiTokenCreated | null>(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState("");

  const refresh = useCallback(async () => {
    setTokens(await api.get<ApiToken[]>("/api/tokens"));
  }, []);

  useEffect(() => {
    refresh().catch((err: Error) => setError(err.message));
  }, [refresh, setError]);

  const generate = async () => {
    setBusy(true);
    setError("");
    setCopied("");
    try {
      const next = await api.post<ApiTokenCreated>("/api/tokens", { name });
      setCreated(next);
      setName("Grok Bot");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not generate a token");
    } finally {
      setBusy(false);
    }
  };

  const copy = async (value: string, label: string) => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(label);
    } catch {
      setError("Clipboard unavailable. Copy the token manually.");
    }
  };

  const agentSnippet = () => {
    const origin = window.location.origin;
    const token = created?.token || "sensei_YOUR_TOKEN";
    return [
      "You are helping me practice Japanese with the Sensei app.",
      `Base URL: ${origin}`,
      `Authorization: Bearer ${token}`,
      "or X-API-Key: " + token,
      `1. GET ${origin}/api/agent/context — read vocabulary, active grammar, settings, review_stats, and weak_spots.`,
      "Prefer generating sentences that target weak_spots (hardest grammar points, directions, and politeness styles with high Difficult rates).",
      `2. POST ${origin}/api/practice/queue with JSON { "items": [ ... ] }`,
      `3. POST ${origin}/api/agent/words to add pre-filled vocabulary`,
      "Declare every content word in each sentence that is not already in the user's vocabulary in new_words (surface, reading, meaning, part_of_speech, dict_form, dict_reading) and mark matching tokens with \"is_new\": true.",
      "The API validates that every kanji in each sentence appears in either the user's vocabulary or new_words.",
    ].join("\n");
  };

  return (
    <div className="settings-card stack">
      <h3 className="section-title">Agent API Tokens</h3>
      <p className="section-copy">
        Generate a personal token so an external agent can read your study context and add sentences to your pool. The raw token is
        shown only once.
      </p>
      <label className="field">
        Token label
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Grok Bot" />
      </label>
      <button className="btn primary" disabled={busy || !name.trim()} onClick={generate}>
        {busy ? "Generating…" : "Generate Token"}
      </button>

      {created && (
        <div className="token-reveal stack">
          <p>
            Copy this token now. It will not be shown again.
          </p>
          <code className="token-value">{created.token}</code>
          <div className="row">
            <button className="btn primary" onClick={() => copy(created.token, "Token copied.")}>
              Copy
            </button>
            <button className="btn quiet" onClick={() => copy(agentSnippet(), "Agent instructions copied.")}>
              Copy agent instructions
            </button>
          </div>
        </div>
      )}

      {tokens.length === 0 && <p className="muted">No active tokens yet.</p>}
      {tokens.map((token) => (
        <article className="token-card" key={token.id}>
          <div className="spread">
            <strong>{token.name}</strong>
            <span className="badge">{token.token_prefix}…</span>
          </div>
          <p className="muted">
            Created {formatTimestamp(token.created_at)} · Last used {formatTimestamp(token.last_used_at)}
          </p>
          <button
            className="btn quiet danger"
            onClick={async () => {
              try {
                await api.delete(`/api/tokens/${token.id}`);
                if (created?.id === token.id) setCreated(null);
                await refresh();
              } catch (err) {
                setError(err instanceof Error ? err.message : "Could not revoke token");
              }
            }}
          >
            Revoke
          </button>
        </article>
      ))}

      <button className="btn quiet" onClick={() => copy(agentSnippet(), "Agent instructions copied.")}>
        Copy agent instructions
      </button>
      {copied && <div className="banner ok">{copied}</div>}
    </div>
  );
}

function ImportBatchPanel({
  setError,
  refreshSettings,
}: {
  setError: (value: string) => void;
  refreshSettings: () => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [payload, setPayload] = useState("");
  const [message, setMessage] = useState("");

  const copyPrompt = async () => {
    const origin = window.location.origin;
    const prompt = [
      "You are helping me practice Japanese with the Sensei app.",
      `1. GET ${origin}/api/agent/context and read vocabulary, active grammar, settings, review_stats, weak_spots, and batch_schema.`,
      "2. Generate 10 practice sentences that reuse my known words, follow the current direction/politeness settings, introduce 1-2 natural new words, and focus on weak_spots (grammar, direction, and politeness with high Difficult rates).",
      `3. POST ${origin}/api/practice/queue with JSON matching batch_schema: { \"items\": [ ... ] }.`,
      "Every content word in a sentence that is not already in the user's vocabulary must be declared in new_words with surface, reading, meaning, part_of_speech, dict_form, and dict_reading, and marked with \"is_new\": true in tokens.",
      "The API validates that all kanji in each sentence appear in either the user's vocabulary or new_words.",
      "Send Authorization: Bearer <personal Sensei token> or X-API-Key: <personal Sensei token>. Generate the token in Settings.",
    ].join("\n");
    try {
      await navigator.clipboard.writeText(prompt);
      setMessage("Copied agent prompt.");
    } catch {
      setPayload(prompt);
      setOpen(true);
      setMessage("Clipboard unavailable. The prompt is in the box below.");
    }
  };

  const importBatch = async () => {
    setError("");
    setMessage("");
    try {
      const parsed = JSON.parse(payload) as unknown;
      const body = Array.isArray(parsed) ? { items: parsed } : parsed;
      const result = await api.post<QueueWriteResult>("/api/practice/queue", body);
      setMessage(`Imported ${result.added} sentence${result.added === 1 ? "" : "s"}. Pool: ${result.queue_count}.`);
      setPayload("");
      await refreshSettings();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not import JSON batch");
    }
  };

  return (
    <div className="stack">
      <div className="row">
        <button className="btn quiet" onClick={() => setOpen((value) => !value)}>
          {open ? "Hide JSON import" : "Import JSON Batch"}
        </button>
        <button className="btn quiet" onClick={copyPrompt}>
          Copy Agent Prompt
        </button>
      </div>
      {open && (
        <div className="panel stack">
          <label className="field">
            Paste a practice batch
            <textarea
              value={payload}
              onChange={(e) => setPayload(e.target.value)}
              placeholder='{"items":[{"direction":"jp_to_en","japanese":"...","english":"...","politeness":"polite"}]}'
            />
          </label>
          <button className="btn primary" disabled={!payload.trim()} onClick={importBatch}>
            Add batch to pool
          </button>
        </div>
      )}
      {message && <div className="banner ok">{message}</div>}
    </div>
  );
}
