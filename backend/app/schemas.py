from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


DirectionMode = Literal["alternating", "jp_to_en", "en_to_jp"]
PracticeDirection = Literal["jp_to_en", "en_to_jp"]
PolitenessStyle = Literal["mixed", "polite", "plain"]
Politeness = Literal["plain", "polite"]


class WordOut(BaseModel):
    id: int
    surface: str
    reading: str
    meaning: str
    pos: str
    practice_count: int
    last_practiced_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class WordCreate(BaseModel):
    surface: str | None = None
    reading: str | None = None
    meaning: str | None = None
    pos: str | None = None
    text: str | None = None


class WordUpdate(BaseModel):
    surface: str | None = None
    reading: str | None = None
    meaning: str | None = None
    pos: str | None = None


class WordImportResult(BaseModel):
    added: list[WordOut]
    skipped: list[str]
    message: str


class GrammarOut(BaseModel):
    id: int
    name: str
    pattern: str
    notes: str
    example: str
    active: bool
    practice_count: int
    last_practiced_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class GrammarCreate(BaseModel):
    name: str
    pattern: str = ""
    notes: str = ""
    example: str = ""
    active: bool = True


class GrammarUpdate(BaseModel):
    name: str | None = None
    pattern: str | None = None
    notes: str | None = None
    example: str | None = None
    active: bool | None = None


class SettingsOut(BaseModel):
    furigana_default: bool
    politeness_hint_default: bool
    grammar_hint_default: bool
    direction_mode: DirectionMode
    politeness_style: PolitenessStyle
    new_words_min: int
    new_words_max: int
    llm_model_override: str | None
    llm_model: str
    effective_llm_model: str
    database: str

    model_config = {"from_attributes": True}


class SettingsUpdate(BaseModel):
    furigana_default: bool | None = None
    politeness_hint_default: bool | None = None
    grammar_hint_default: bool | None = None
    direction_mode: DirectionMode | None = None
    politeness_style: PolitenessStyle | None = None
    new_words_min: int | None = Field(default=None, ge=0, le=3)
    new_words_max: int | None = Field(default=None, ge=0, le=3)
    llm_model_override: str | None = None

    @field_validator("llm_model_override")
    @classmethod
    def empty_override_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class SentenceToken(BaseModel):
    surface: str
    reading: str | None = None
    is_new: bool = False
    meaning: str | None = None
    pos: str | None = None
    dict_form: str | None = None
    dict_reading: str | None = None


class PracticeCard(BaseModel):
    id: str
    direction: PracticeDirection
    politeness: Politeness
    japanese: str
    english: str
    tokens: list[SentenceToken]
    new_words: list[SentenceToken]
    grammar_id: int | None = None
    grammar_name: str | None = None
    grammar_pattern: str | None = None
    note: str | None = None
    focus_words: list[str] = Field(default_factory=list)


class EnrichedWord(BaseModel):
    input: str = Field(description="The original pasted word")
    surface: str = Field(description="Dictionary form of the word")
    reading: str = Field(description="Hiragana or katakana reading")
    meaning: str = Field(description="Concise English meaning")
    pos: str = Field(description="Part of speech, e.g. Noun, Verb, i-Adj, na-Adj")


class WordEnrichmentResult(BaseModel):
    words: list[EnrichedWord]


class GeneratedSentence(BaseModel):
    japanese: str = Field(description="Full Japanese sentence")
    english: str = Field(description="Natural English translation")
    politeness: Politeness
    tokens: list[SentenceToken] = Field(
        description="Tokens whose surfaces concatenate to the Japanese sentence"
    )
    used_word_surfaces: list[str] = Field(
        default_factory=list,
        description="Dictionary forms of known vocabulary used in the sentence",
    )
    grammar_name: str | None = None
    grammar_pattern: str | None = None
    note: str | None = Field(
        default=None, description="Short note about words and grammar used"
    )


class SeedResult(BaseModel):
    words_added: int
    grammar_added: int
    message: str
