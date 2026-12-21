from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.auth import CurrentUser, get_current_user
from app.database import configure_database, init_db
from app.routers import agent, grammar, practice, settings, tokens, words
from app.routers.words import seed_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_database()
    init_db()
    yield


app = FastAPI(title="Sensei", version="1.1.0", lifespan=lifespan)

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
app.include_router(tokens.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/me")
def me(user: CurrentUser = Depends(get_current_user)) -> dict[str, str | None]:
    return {"id": user.id, "email": user.email, "name": user.name}
