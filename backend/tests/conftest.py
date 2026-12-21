from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth import reset_jwks_cache
from app.config import get_settings
from app.database import configure_database, get_db, get_session_factory, init_db
from app.llm import set_llm_client_factory
from app.main import app
from app.schemas import EnrichedWord, GeneratedSentence, SentenceToken


SAMPLE_ENRICHMENT = {
    "聞く": EnrichedWord(input="聞く", surface="聞く", reading="きく", meaning="to listen, to ask", pos="Verb"),
    "美味しい": EnrichedWord(input="美味しい", surface="美味しい", reading="おいしい", meaning="delicious", pos="i-Adj"),
    "天気": EnrichedWord(input="天気", surface="天気", reading="てんき", meaning="weather", pos="Noun"),
    "歩く": EnrichedWord(input="歩く", surface="歩く", reading="あるく", meaning="to walk", pos="Verb"),
    "静か": EnrichedWord(input="静か", surface="静か", reading="しずか", meaning="quiet", pos="na-Adj"),
}


class FakeLLM:
    def __init__(self, model_name: str | None = None) -> None:
        self.model_name = model_name
        self.generated_calls: list[dict] = []

    def enrich_words(self, surfaces: list[str]) -> list[EnrichedWord]:
        results = []
        for surface in surfaces:
            preset = SAMPLE_ENRICHMENT.get(surface)
            if preset:
                results.append(preset)
            else:
                results.append(
                    EnrichedWord(
                        input=surface,
                        surface=surface,
                        reading="かな",
                        meaning=f"meaning of {surface}",
                        pos="Word",
                    )
                )
        return results

    def generate_sentence(self, **kwargs) -> GeneratedSentence:  # type: ignore[no-untyped-def]
        self.generated_calls.append(kwargs)
        politeness = kwargs["politeness"]
        grammar = kwargs.get("grammar")
        ending = "聞いています。" if politeness == "polite" else "聞いている。"
        japanese = f"今、友達と音楽を{ending}"
        tokens = [
            SentenceToken(
                surface="今",
                reading="いま",
                is_new=True,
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
                is_new=True,
                meaning="music",
                pos="Noun",
                dict_form="音楽",
                dict_reading="おんがく",
            ),
            SentenceToken(surface="を"),
            SentenceToken(surface=ending, reading="きいています。" if politeness == "polite" else "きいている。"),
        ]
        return GeneratedSentence(
            japanese=japanese,
            english="Right now I am listening to music with a friend.",
            politeness=politeness,
            tokens=tokens,
            used_word_surfaces=["友達", "聞く"],
            grammar_name=grammar["name"] if grammar else None,
            grammar_pattern=grammar["pattern"] if grammar else None,
            note="Practice sentence",
        )


def _disable_auth_env(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("NEON_AUTH_JWKS_URL", raising=False)
    monkeypatch.delenv("NEON_AUTH_BASE_URL", raising=False)
    monkeypatch.delenv("SENSEI_API_TOKEN", raising=False)
    get_settings.cache_clear()
    reset_jwks_cache()


@pytest.fixture()
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture()
def client(tmp_path, fake_llm: FakeLLM, monkeypatch) -> Generator[TestClient, None, None]:
    db_url = f"sqlite:///{tmp_path / 'test.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    _disable_auth_env(monkeypatch)
    configure_database(db_url)
    init_db()

    set_llm_client_factory(lambda model_name=None: fake_llm)

    def _override_db() -> Generator[Session, None, None]:
        session = get_session_factory()()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    set_llm_client_factory(__import__("app.llm", fromlist=["LangChainLLMClient"]).LangChainLLMClient)
    get_settings.cache_clear()
    reset_jwks_cache()
