import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator


DirectionMode = Literal["alternating", "jp_to_en", "en_to_jp"]
PracticeDirection = Literal["jp_to_en", "en_to_jp"]
PolitenessStyle = Literal["mixed", "polite", "plain"]
Politeness = Literal["plain", "polite"]
GenerationMode = Literal["auto", "queue_only", "live_api"]
Rating = Literal["easy", "okay", "difficult"]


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


PromptTemplates = dict[
    Literal["batch", "instructions", "feedback"],
    Annotated[str, Field(min_length=1, max_length=12000, pattern=r"\S")],
]


class SettingsOut(BaseModel):
    prompt_templates: PromptTemplates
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
    generation_mode: GenerationMode
    queue_count: int
    llm_configured: bool

    model_config = {"from_attributes": True}


class SettingsUpdate(BaseModel):
    prompt_templates: PromptTemplates | None = None
    furigana_default: bool | None = None
    politeness_hint_default: bool | None = None
    grammar_hint_default: bool | None = None
    direction_mode: DirectionMode | None = None
    politeness_style: PolitenessStyle | None = None
    new_words_min: int | None = Field(default=None, ge=0, le=3)
    new_words_max: int | None = Field(default=None, ge=0, le=3)
    llm_model_override: str | None = None
    generation_mode: GenerationMode | None = None

    @field_validator("prompt_templates")
    @classmethod
    def reject_personal_tokens(cls, value: PromptTemplates | None) -> PromptTemplates | None:
        if value and any(re.search(r"sensei_[A-Za-z0-9_-]{43}", text) for text in value.values()):
            raise ValueError("Use a placeholder instead of saving a personal API token")
        return value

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
    last_rating: Rating | None = None
    easy_streak: int = 0
    review_count: int = 0
    next_review_at: datetime | None = None
    suggest_retire: bool = False


class RateIn(BaseModel):
    queue_item_id: int
    rating: Rating


class RateOut(BaseModel):
    queue_item_id: int
    rating: Rating
    last_rating: Rating
    easy_streak: int
    review_count: int
    next_review_at: datetime
    suggest_retire: bool


class RatingCounts(BaseModel):
    easy: int = 0
    okay: int = 0
    difficult: int = 0
    total: int = 0


class StatsBucket(BaseModel):
    key: str
    label: str
    reviews: int
    easy: int
    okay: int
    difficult: int
    difficult_rate: float


class StatsOut(BaseModel):
    reviews_today: int
    reviews_last_7_days: int
    reviews_all_time: int
    ratings: RatingCounts
    by_direction: list[StatsBucket]
    by_politeness: list[StatsBucket]
    by_grammar: list[StatsBucket]
    pool_count: int
    due_count: int


class WeakSpotItem(BaseModel):
    key: str
    label: str
    reviews: int
    difficult: int
    difficult_rate: float


class ReviewStatsSummary(BaseModel):
    reviews_today: int
    reviews_last_7_days: int
    reviews_all_time: int
    ratings: RatingCounts


class WeakSpotsOut(BaseModel):
    grammar: list[WeakSpotItem]
    directions: list[WeakSpotItem]
    politeness: list[WeakSpotItem]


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


class QueueNewWord(BaseModel):
    surface: str
    reading: str = ""
    meaning: str = ""
    part_of_speech: str = Field(default="", alias="pos")
    dict_form: str | None = None
    dict_reading: str | None = None

    model_config = {"populate_by_name": True}


class QueueItemIn(BaseModel):
    direction: PracticeDirection
    japanese: str
    english: str
    politeness: Politeness
    tokens: list[SentenceToken] = Field(default_factory=list)
    grammar_name: str | None = None
    grammar_pattern: str | None = None
    known_word_ids: list[int] = Field(default_factory=list)
    known_word_terms: list[str] = Field(default_factory=list)
    new_words: list[QueueNewWord] = Field(default_factory=list)
    notes: str | None = None
    note: str | None = None

    @field_validator("japanese", "english")
    @classmethod
    def require_text(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be empty")
        return stripped


class QueueBatchIn(BaseModel):
    items: list[QueueItemIn] = Field(min_length=1, max_length=50)


class QueueItemOut(BaseModel):
    id: int
    direction: PracticeDirection
    japanese: str
    english: str
    politeness: Politeness
    tokens: list[SentenceToken]
    grammar_name: str | None
    grammar_pattern: str | None
    known_word_ids: list[int]
    known_word_terms: list[str]
    new_words: list[QueueNewWord]
    notes: str | None
    created_at: datetime
    consumed_at: datetime | None

    model_config = {"from_attributes": True}


class QueueWriteResult(BaseModel):
    added: int
    queue_count: int


class QueueListOut(BaseModel):
    queue_count: int
    items: list[QueueItemOut]


class AgentWordIn(BaseModel):
    term: str
    reading: str
    meaning: str
    part_of_speech: str = Field(default="", alias="pos")

    model_config = {"populate_by_name": True}

    @field_validator("term", "reading", "meaning")
    @classmethod
    def require_text(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be empty")
        return stripped


class AgentWordsIn(BaseModel):
    words: list[AgentWordIn] = Field(min_length=1, max_length=200)


class AgentWordsResult(BaseModel):
    added: int
    updated: int
    words: list[WordOut]


class AgentVocabItem(BaseModel):
    id: int
    term: str
    reading: str
    meaning: str
    part_of_speech: str
    practice_count: int
    last_practiced_at: datetime | None


class AgentContextOut(BaseModel):
    vocabulary: list[AgentVocabItem]
    active_grammar: list[GrammarOut]
    settings: dict
    queue_count: int
    review_stats: ReviewStatsSummary
    weak_spots: WeakSpotsOut
    batch_schema: dict
    example_payload: dict


class ApiTokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def require_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be empty")
        return stripped


class ApiTokenOut(BaseModel):
    id: int
    name: str
    token_prefix: str
    created_at: datetime
    last_used_at: datetime | None

    model_config = {"from_attributes": True}


class ApiTokenCreated(ApiTokenOut):
    token: str


QUEUE_BATCH_SCHEMA = {
    "type": "object",
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "minItems": 1,
            "maxItems": 50,
            "items": {
                "type": "object",
                "required": ["direction", "japanese", "english", "politeness"],
                "properties": {
                    "direction": {"enum": ["jp_to_en", "en_to_jp"]},
                    "japanese": {"type": "string"},
                    "english": {"type": "string"},
                    "politeness": {"enum": ["plain", "polite"]},
                    "tokens": {
                        "type": "array",
                        "description": "Furigana ruby segments whose surfaces concatenate to japanese",
                        "items": {
                            "type": "object",
                            "required": ["surface"],
                            "properties": {
                                "surface": {"type": "string"},
                                "reading": {"type": ["string", "null"]},
                                "is_new": {"type": "boolean"},
                                "meaning": {"type": ["string", "null"]},
                                "pos": {"type": ["string", "null"]},
                                "dict_form": {"type": ["string", "null"]},
                                "dict_reading": {"type": ["string", "null"]},
                            },
                        },
                    },
                    "grammar_name": {"type": ["string", "null"]},
                    "grammar_pattern": {"type": ["string", "null"]},
                    "known_word_ids": {"type": "array", "items": {"type": "integer"}},
                    "known_word_terms": {"type": "array", "items": {"type": "string"}},
                    "new_words": {
                        "type": "array",
                        "description": (
                            "Every content word in `japanese` that is not already in the user's "
                            "`vocabulary` must be declared here. Include surface, reading, meaning, "
                            "part_of_speech, dict_form, and dict_reading. For conjugated verbs/"
                            "adjectives, put the conjugated surface in `surface` and the dictionary "
                            "form in `dict_form` / `dict_reading`. Matching `tokens` entries should "
                            'set `"is_new": true`.'
                        ),
                        "items": {
                            "type": "object",
                            "required": ["surface"],
                            "properties": {
                                "surface": {"type": "string"},
                                "reading": {"type": "string"},
                                "meaning": {"type": "string"},
                                "part_of_speech": {"type": "string"},
                                "dict_form": {
                                    "type": ["string", "null"],
                                    "description": "Dictionary form (required for conjugated verbs/adjectives)",
                                },
                                "dict_reading": {
                                    "type": ["string", "null"],
                                    "description": "Reading of the dictionary form",
                                },
                            },
                        },
                    },
                    "notes": {"type": ["string", "null"]},
                },
            },
        }
    },
}

QUEUE_EXAMPLE_PAYLOAD = {
    "items": [
        {
            "direction": "jp_to_en",
            "japanese": "今、友達と音楽を聞いています。",
            "english": "Right now I am listening to music with a friend.",
            "politeness": "polite",
            "tokens": [
                {"surface": "今", "reading": "いま", "is_new": True, "meaning": "now", "pos": "Noun", "dict_form": "今", "dict_reading": "いま"},
                {"surface": "、"},
                {"surface": "友達", "reading": "ともだち"},
                {"surface": "と"},
                {"surface": "音楽", "reading": "おんがく", "is_new": True, "meaning": "music", "pos": "Noun", "dict_form": "音楽", "dict_reading": "おんがく"},
                {"surface": "を"},
                {"surface": "聞いています", "reading": "きいています"},
                {"surface": "。"},
            ],
            "grammar_name": "Progressive て-form",
            "grammar_pattern": "〜ています",
            "known_word_ids": [],
            "known_word_terms": ["友達", "聞く"],
            "new_words": [
                {
                    "surface": "今",
                    "reading": "いま",
                    "meaning": "now",
                    "part_of_speech": "Noun",
                    "dict_form": "今",
                    "dict_reading": "いま",
                },
                {
                    "surface": "音楽",
                    "reading": "おんがく",
                    "meaning": "music",
                    "part_of_speech": "Noun",
                    "dict_form": "音楽",
                    "dict_reading": "おんがく",
                },
            ],
            "notes": "Uses known words 友達 and 聞く with Progressive て-form.",
        }
    ]
}
