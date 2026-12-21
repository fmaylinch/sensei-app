from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import configure_database, get_session_factory, init_db
from app.routers import agent, grammar, practice, settings, words
from app.routers.words import seed_router
from app.services import get_or_create_settings


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_database()
    init_db()
    db = get_session_factory()()
    try:
        get_or_create_settings(db)
    finally:
        db.close()
    yield


app = FastAPI(title="Sensei", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(words.router)
app.include_router(seed_router)
app.include_router(grammar.router)
app.include_router(practice.router)
app.include_router(settings.router)
app.include_router(agent.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
