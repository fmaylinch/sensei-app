from __future__ import annotations

from typing import Protocol

from app.config import get_settings
from app.schemas import EnrichedWord, GeneratedSentence, SentenceToken, WordEnrichmentResult


DEMO_WORDS = {
    "天気": ("てんき", "weather", "Noun"),
    "歩く": ("あるく", "to walk", "Verb"),
    "静か": ("しずか", "quiet", "na-Adj"),
    "聞く": ("きく", "to listen, to ask", "Verb"),
    "美味しい": ("おいしい", "delicious", "i-Adj"),
}


class LLMError(RuntimeError):
    pass


class LLMClient(Protocol):
    def enrich_words(self, surfaces: list[str]) -> list[EnrichedWord]: ...

    def generate_sentence(
        self,
        *,
        known_words: list[dict[str, str]],
        focus_words: list[dict[str, str]],
        grammar: dict[str, str] | None,
        politeness: str,
        new_word_count: int,
    ) -> GeneratedSentence: ...


class LangChainLLMClient:
    def __init__(self, model_name: str | None = None) -> None:
        self.model_name = model_name or get_settings().llm_model

    def _chat(self):
        try:
            from langchain.chat_models import init_chat_model
        except ImportError as exc:  # pragma: no cover
            raise LLMError("LangChain is not installed") from exc
        try:
            return init_chat_model(self.model_name, temperature=0.4)
        except Exception as exc:  # pragma: no cover - provider/config errors
            raise LLMError(f"Could not initialize LLM '{self.model_name}': {exc}") from exc

    def enrich_words(self, surfaces: list[str]) -> list[EnrichedWord]:
        llm = self._chat().with_structured_output(WordEnrichmentResult)
        prompt = (
            "You are a careful Japanese teacher. For each input word, return the "
            "dictionary form, reading in hiragana (katakana for loanwords), a concise "
            "English meaning, and part of speech (Noun, Verb, i-Adj, na-Adj, Adverb, "
            "Expression, or Other).\n"
            "Keep the same order as the inputs. If a word is already kana, use that as "
            "the reading.\n\n"
            f"Words:\n" + "\n".join(f"- {word}" for word in surfaces)
        )
        try:
            result = llm.invoke(prompt)
        except Exception as exc:
            raise LLMError(f"Word enrichment failed: {exc}") from exc
        if not isinstance(result, WordEnrichmentResult):
            result = WordEnrichmentResult.model_validate(result)
        by_input = {item.input.strip(): item for item in result.words}
        enriched: list[EnrichedWord] = []
        for surface in surfaces:
            item = by_input.get(surface)
            if item is None and result.words:
                item = result.words[min(len(enriched), len(result.words) - 1)]
            if item is None:
                raise LLMError(f"LLM did not return data for '{surface}'")
            enriched.append(
                EnrichedWord(
                    input=surface,
                    surface=(item.surface or surface).strip() or surface,
                    reading=(item.reading or "").strip(),
                    meaning=(item.meaning or "").strip(),
                    pos=(item.pos or "Word").strip(),
                )
            )
        return enriched

    def generate_sentence(
        self,
        *,
        known_words: list[dict[str, str]],
        focus_words: list[dict[str, str]],
        grammar: dict[str, str] | None,
        politeness: str,
        new_word_count: int,
    ) -> GeneratedSentence:
        llm = self._chat().with_structured_output(GeneratedSentence)
        known_lines = "\n".join(
            f"- {w['surface']} ({w['reading']}): {w['meaning']} [{w['pos']}]" for w in known_words
        )
        focus_lines = "\n".join(
            f"- {w['surface']} ({w['reading']}): {w['meaning']}" for w in focus_words
        )
        grammar_block = (
            "No grammar point is required."
            if grammar is None
            else (
                f"Use this grammar point naturally:\n"
                f"- name: {grammar['name']}\n"
                f"- pattern: {grammar['pattern']}\n"
                f"- notes: {grammar.get('notes', '')}\n"
                f"- example: {grammar.get('example', '')}"
            )
        )
        prompt = f"""
You write short, natural Japanese study sentences for an intermediate learner.

Requirements:
- Write exactly one Japanese sentence and a natural English translation.
- Politeness must be "{politeness}" ({'です/ます' if politeness == 'polite' else 'plain/casual form'}).
- Prefer the learner's known vocabulary. Try to use several of the focus words.
- Introduce exactly {new_word_count} natural new content word(s) that are not in the known list.
- Do not introduce extra new content words beyond that count. Particles and です/ます endings are fine.
- {grammar_block}
- Tokenize the Japanese sentence. Token surfaces concatenated in order MUST equal the japanese field exactly, including punctuation.
- For each token with kanji, provide a kana reading of that token as it appears (including conjugations).
- Mark new content words with is_new=true and fill meaning, pos, dict_form, and dict_reading.
- used_word_surfaces should list dictionary forms of known words that appear.

Known words:
{known_lines or '- (none)'}

Focus words to prioritize:
{focus_lines or '- (none)'}
""".strip()
        try:
            result = llm.invoke(prompt)
        except Exception as exc:
            raise LLMError(f"Sentence generation failed: {exc}") from exc
        if not isinstance(result, GeneratedSentence):
            result = GeneratedSentence.model_validate(result)
        return normalize_generated_sentence(result, politeness)


def normalize_generated_sentence(result: GeneratedSentence, politeness: str) -> GeneratedSentence:
    tokens = result.tokens or []
    concatenated = "".join(token.surface for token in tokens)
    japanese = concatenated or result.japanese
    if result.politeness not in {"plain", "polite"}:
        result.politeness = "polite" if politeness == "polite" else "plain"
    if not tokens and japanese:
        tokens = [SentenceToken(surface=japanese)]
    return GeneratedSentence(
        japanese=japanese,
        english=result.english.strip(),
        politeness=result.politeness if result.politeness in {"plain", "polite"} else politeness,  # type: ignore[arg-type]
        tokens=tokens,
        used_word_surfaces=result.used_word_surfaces,
        grammar_name=result.grammar_name,
        grammar_pattern=result.grammar_pattern,
        note=result.note,
    )


class DemoLLMClient:
    """Deterministic stand-in used only when SENSEI_DEMO_LLM=1."""

    def __init__(self, model_name: str | None = None) -> None:
        self.model_name = model_name

    def enrich_words(self, surfaces: list[str]) -> list[EnrichedWord]:
        results = []
        for surface in surfaces:
            reading, meaning, pos = DEMO_WORDS.get(surface, ("かな", f"meaning of {surface}", "Word"))
            results.append(
                EnrichedWord(input=surface, surface=surface, reading=reading, meaning=meaning, pos=pos)
            )
        return results

    def generate_sentence(
        self,
        *,
        known_words: list[dict[str, str]],
        focus_words: list[dict[str, str]],
        grammar: dict[str, str] | None,
        politeness: str,
        new_word_count: int,
    ) -> GeneratedSentence:
        ending = "聞いています。" if politeness == "polite" else "聞いている。"
        reading = "きいています。" if politeness == "polite" else "きいている。"
        tokens = [
            SentenceToken(
                surface="今",
                reading="いま",
                is_new=new_word_count > 0,
                meaning="now",
                pos="Noun",
                dict_form="今",
                dict_reading="いま",
            ),
            SentenceToken(surface="、"),
            SentenceToken(surface="友達", reading="ともだち"),
            SentenceToken(surface="と"),
            SentenceToken(
                surface="音楽",
                reading="おんがく",
                is_new=new_word_count > 1,
                meaning="music",
                pos="Noun",
                dict_form="音楽",
                dict_reading="おんがく",
            ),
            SentenceToken(surface="を"),
            SentenceToken(
                surface="聞いています" if politeness == "polite" else "聞いている",
                reading="きいています" if politeness == "polite" else "きいている",
            ),
            SentenceToken(surface="。"),
        ]
        if new_word_count == 0:
            tokens = [
                SentenceToken(surface="友達", reading="ともだち"),
                SentenceToken(surface="と"),
                SentenceToken(surface="本", reading="ほん"),
                SentenceToken(surface="を"),
                SentenceToken(
                    surface="読んでいます" if politeness == "polite" else "読んでいる",
                    reading="よんでいます" if politeness == "polite" else "よんでいる",
                ),
                SentenceToken(surface="。"),
            ]
        japanese = "".join(token.surface for token in tokens)
        english = (
            "Right now I am listening to music with a friend."
            if new_word_count
            else "I am reading a book with a friend."
        )
        return GeneratedSentence(
            japanese=japanese,
            english=english,
            politeness="polite" if politeness == "polite" else "plain",
            tokens=tokens,
            used_word_surfaces=["友達", "聞く"] if new_word_count else ["友達", "本", "読む"],
            grammar_name=grammar["name"] if grammar else None,
            grammar_pattern=grammar["pattern"] if grammar else None,
            note="Demo sentence for local preview.",
        )


_client_factory = LangChainLLMClient


def get_llm_client(model_name: str | None = None) -> LLMClient:
    if _client_factory is LangChainLLMClient and get_settings().sensei_demo_llm:
        return DemoLLMClient(model_name)
    return _client_factory(model_name)


def set_llm_client_factory(factory) -> None:  # type: ignore[no-untyped-def]
    global _client_factory
    _client_factory = factory
