# Sensei

Sensei is a mobile-friendly web app for studying Japanese vocabulary and grammar through practice sentences. Paste the words you already know, keep a list of grammar patterns, and practice Japanese → English or English → Japanese with furigana, politeness, and grammar hints.

Each signed-in user has a private vocabulary list, grammar list, settings, and practice pool. External agents use a personal API token generated in Settings.

Sentences can be generated live with LangChain, or imported as a pre-generated JSON batch from any external agent. The app boots without `OPENAI_API_KEY`; live generation and word auto-fill need a provider key, while pool practice does not.

## Stack

- **Frontend:** React + Vite + TypeScript, Neon Auth (`@neon/auth`)
- **Backend:** Python, FastAPI, LangChain (`init_chat_model`)
- **Auth:** Neon Auth (Managed Better Auth) with EdDSA JWTs, plus per-user `sensei_` API tokens
- **Database:** PostgreSQL in production via `DATABASE_URL`, with automatic local SQLite fallback (`sqlite:///./sensei.db`)
- **Hosting:** one Vercel project serves the React app and the `/api/*` FastAPI routes

## Local development

### Backend

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
export OPENAI_API_KEY=sk-...          # optional if you practice from the pool
export LLM_MODEL=openai:gpt-4o-mini   # optional; this is the default
cd backend
uvicorn main:app --reload --port 8000
```

Tables are created automatically on startup, including a safe upgrade of existing v1 databases. Local data is stored in `backend/sensei.db` unless `DATABASE_URL` is set.

If `NEON_AUTH_JWKS_URL` and `NEON_AUTH_BASE_URL` are unset, the API runs in local development mode and scopes data to a single local user.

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

Leave `VITE_NEON_AUTH_URL` unset for local development without sign-in. To use Neon Auth locally, set `VITE_NEON_AUTH_URL` in `frontend/.env.local` and the matching backend variables below.

### Tests

```bash
source .venv/bin/activate
cd backend
pytest
```

LLM calls are mocked, so tests do not need an API key. Auth isolation tests mock JWT verification.

To preview live generation without a provider key, start the backend with `SENSEI_DEMO_LLM=1`. That uses canned enrichments and sentences and is not intended for production.

```bash
cd frontend
npm run build
```

## Environment variables

| Variable | Required | Purpose |
| --- | --- | --- |
| `OPENAI_API_KEY` | Only for live OpenAI generation | OpenAI key used by LangChain |
| `LLM_MODEL` | No | LangChain model id, default `openai:gpt-4o-mini`. Swap providers with values such as `anthropic:claude-3-5-haiku` and the matching API key |
| `DATABASE_URL` | Yes on Vercel | PostgreSQL URL. If unset, the app uses SQLite locally |
| `VITE_NEON_AUTH_URL` | Yes on Vercel | Neon Auth base URL used by the React client. Leave unset locally to skip the sign-in screen |
| `NEON_AUTH_BASE_URL` | Yes on Vercel | Same Neon Auth base URL, used by the API to verify JWT issuer/audience |
| `NEON_AUTH_JWKS_URL` | Yes on Vercel | JWKS URL for EdDSA (Ed25519) JWT verification. If unset, the API derives it from `NEON_AUTH_BASE_URL` |
| `ANTHROPIC_API_KEY` / `GOOGLE_API_KEY` / `XAI_API_KEY` | Only if selected | Provider keys for non-OpenAI models |

You can also set an optional model override in the Settings tab. The backend still reads the provider key from the environment.

Neon Auth JWTs expire after 15 minutes. The frontend fetches a fresh token from the auth client and retries once after a `401`.

## Accounts and personal API tokens

1. Sign up or sign in with email/password, or continue with Google.
2. Open **Settings** to see the signed-in email and **Sign Out**.
3. Under **Agent API Tokens**, enter a label such as `Grok Bot` and click **Generate Token**.
4. Copy the raw `sensei_…` token immediately. Sensei stores only a SHA-256 hash, so the token cannot be shown again.
5. Revoke a token at any time. Revoked tokens receive `401`.

Existing v1 rows are migrated in place and claimed by the first signed-in user who has no study data yet.

## Customizing agent prompts

Open **Settings → Edit agent prompts** to edit the text used by **Copy Agent Prompt**, **Copy agent instructions**, and **Copy for LLM**. Expand a prompt, tap a placeholder to insert it, then preview and save. **Restore default** takes effect when you save. Only customized templates are stored with your account.

Sensei fills in `{{base_url}}` from the current site and practice fields such as `{{sentence}}`, `{{attempt}}`, and `{{reference}}` from the current card. In agent instructions, `{{token}}` uses a newly generated token while it is visible and falls back to `sensei_YOUR_TOKEN` otherwise. The preview always uses the fallback. Never paste credentials into a template.

## Agent / Queue API

External agents fetch study context and push ready-made sentences for the token owner's account. Send either header:

```bash
Authorization: Bearer sensei_YOUR_TOKEN
X-API-Key: sensei_YOUR_TOKEN
```

A signed-in browser session can call the same endpoints with the Neon Auth JWT. Token management (`GET/POST/DELETE /api/tokens`) requires the signed-in session, not a personal API token.

### Fetch context

```bash
curl -sS http://localhost:8000/api/agent/context \
  -H "Authorization: Bearer $SENSEI_USER_TOKEN"
```

The response includes vocabulary sorted by least-recently practiced first (`id`, `term`, `reading`, `meaning`, `part_of_speech`, `practice_count`, `last_practiced_at`), active grammar, current practice settings, `queue_count`, `review_stats` (today / 7-day / all-time totals and Easy/Okay/Difficult counts), `weak_spots` (hardest grammar points, directions, and politeness styles), and a `batch_schema` plus `example_payload` for `POST /api/practice/queue`. Prefer generating new batches that target `weak_spots`.

### Push a batch of sentences

```bash
curl -sS -X POST http://localhost:8000/api/practice/queue \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $SENSEI_USER_TOKEN" \
  -d '{
    "items": [
      {
        "direction": "jp_to_en",
        "japanese": "今、友達と音楽を聞いています。",
        "english": "Right now I am listening to music with a friend.",
        "politeness": "polite",
        "tokens": [
          {"surface": "今", "reading": "いま", "is_new": true, "meaning": "now", "pos": "Noun"},
          {"surface": "、"},
          {"surface": "友達", "reading": "ともだち"},
          {"surface": "と"},
          {"surface": "音楽", "reading": "おんがく"},
          {"surface": "を"},
          {"surface": "聞いています", "reading": "きいています"},
          {"surface": "。"}
        ],
        "grammar_name": "Progressive て-form",
        "grammar_pattern": "〜ています",
        "known_word_terms": ["友達", "聞く"],
        "new_words": [
          {"surface": "今", "reading": "いま", "meaning": "now", "part_of_speech": "Noun"}
        ],
        "notes": "Queued from an external agent"
      }
    ]
  }'
```

`items` must contain 1–50 sentences. The response is `{ "added": N, "queue_count": total }`.

```bash
curl -sS http://localhost:8000/api/practice/queue \
  -H "Authorization: Bearer $SENSEI_USER_TOKEN"
curl -sS -X DELETE http://localhost:8000/api/practice/queue \
  -H "Authorization: Bearer $SENSEI_USER_TOKEN"
```

### Insert pre-filled words

```bash
curl -sS -X POST http://localhost:8000/api/agent/words \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $SENSEI_USER_TOKEN" \
  -d '{
    "words": [
      {"term": "天気", "reading": "てんき", "meaning": "weather", "part_of_speech": "Noun"}
    ]
  }'
```

This upserts by `term` for the authenticated user and does not call an LLM.

### Generation modes

In Settings, `generation_mode` can be:

- `auto` (default): serve a random sentence from the practice pool first; if the pool is empty and an LLM key is configured, generate live; otherwise return a clear empty-pool message
- `queue_only`: never call the LLM (pool only)
- `live_api`: always generate live

Pool sentences stay until you delete them. `POST /api/practice/next?exclude_id=<id>` avoids serving that pool item when others remain.

The Practice screen can also import a JSON batch and copy an agent prompt.

## Deploy on Vercel

1. Import this GitHub repository into Vercel.
2. Set `DATABASE_URL` (Neon, Supabase, Vercel Postgres, or any PostgreSQL URL).
3. Set `VITE_NEON_AUTH_URL`, `NEON_AUTH_BASE_URL`, and `NEON_AUTH_JWKS_URL` from the Neon Auth project.
4. Set `OPENAI_API_KEY` if you want live generation, and optionally `LLM_MODEL`.
5. Deploy.

`vercel.json` uses Vercel Services so the Vite frontend and FastAPI backend build and ship together. `/api/*` goes to FastAPI; every other path goes to the React app.

SQLite is only for local development. Serverless filesystems do not persist, so production needs `DATABASE_URL`.

On startup the API adds `user_id` to existing tables, replaces global unique constraints with per-user uniqueness, and creates `user_api_tokens` without dropping study data.

## Using the app

1. Sign in, then open **Words** and paste Japanese words, load samples, or insert pre-filled words through `/api/agent/words`.
2. Add or pause grammar points on **Grammar**.
3. On **Practice**, generate or draw a sentence from your pool, toggle furigana / politeness / grammar hints, then reveal the translation.
4. Japanese sentences render as a single `<p lang="ja">` block. With furigana off, the sentence is plain text. With furigana on, readings use `<ruby>` and the `<rt>` text is not selectable, which keeps iPhone Speak Selection from duplicating kana.
5. New words appear as pills **below** the sentence. Tap one to inspect it, then **+ Add to word list**.
6. In **Settings**, generate a personal agent token and copy the ready-made agent instructions.

v1 does not include TTS or STT.
