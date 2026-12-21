# Sensei

Sensei is a mobile-friendly web app for studying Japanese vocabulary and grammar through LLM-generated practice sentences. Paste the words you already know, keep a list of grammar patterns, and practice Japanese → English or English → Japanese with furigana, politeness, and grammar hints.

## Stack

- **Frontend:** React + Vite + TypeScript
- **Backend:** Python, FastAPI, LangChain (`init_chat_model`)
- **Database:** PostgreSQL in production via `DATABASE_URL`, with automatic local SQLite fallback (`sqlite:///./sensei.db`)
- **Hosting:** one Vercel project serves the React app and the `/api/*` FastAPI routes

## Local development

### Backend

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
export OPENAI_API_KEY=sk-...          # needed for word auto-fill and sentence generation
export LLM_MODEL=openai:gpt-4o-mini   # optional; this is the default
cd backend
uvicorn main:app --reload --port 8000
```

Tables are created automatically on startup. Local data is stored in `backend/sensei.db` unless `DATABASE_URL` is set.

Optional migrations:

```bash
cd backend
alembic upgrade head
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). Vite proxies `/api` to `http://127.0.0.1:8000`.

### Tests

```bash
source .venv/bin/activate
cd backend
pytest
```

LLM calls are mocked, so tests do not need an API key.

To preview the UI without a provider key, start the backend with `SENSEI_DEMO_LLM=1`. That uses canned enrichments and sentences and is not intended for production.

```bash
cd frontend
npm run build
```

## Environment variables

| Variable | Required | Purpose |
| --- | --- | --- |
| `OPENAI_API_KEY` | Yes, for the default model | OpenAI key used by LangChain |
| `LLM_MODEL` | No | LangChain model id, default `openai:gpt-4o-mini`. Swap providers with values such as `anthropic:claude-3-5-haiku` and the matching API key |
| `DATABASE_URL` | Yes on Vercel | PostgreSQL URL. If unset, the app uses SQLite locally |
| `ANTHROPIC_API_KEY` / `GOOGLE_API_KEY` / `XAI_API_KEY` | Only if selected | Provider keys for non-OpenAI models |

You can also set an optional model override in the Settings tab. The backend still reads the provider key from the environment.

## Deploy on Vercel

1. Import this GitHub repository into Vercel.
2. Set `OPENAI_API_KEY` and `DATABASE_URL` (Neon, Supabase, Vercel Postgres, or any PostgreSQL URL).
3. Optionally set `LLM_MODEL`.
4. Deploy.

`vercel.json` uses Vercel Services so the Vite frontend and FastAPI backend build and ship together. `/api/*` goes to FastAPI; every other path goes to the React app.

SQLite is only for local development. Serverless filesystems do not persist, so production needs `DATABASE_URL`.

## Using the app

1. Open **Words** and paste Japanese words, or tap **Load sample words & grammar**.
2. Add or pause grammar points on **Grammar**.
3. On **Practice**, generate a sentence, toggle furigana / politeness / grammar hints, then reveal the translation.
4. Japanese sentences render as a single `<p lang="ja">` block. With furigana off, the sentence is plain text. With furigana on, readings use `<ruby>` and the `<rt>` text is not selectable, which keeps iPhone Speak Selection from duplicating kana.
5. New words appear as pills **below** the sentence. Tap one to inspect it, then **+ Add to word list**.

v1 does not include TTS or STT.
