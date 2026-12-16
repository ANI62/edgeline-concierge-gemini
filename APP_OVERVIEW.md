# Edgeline Expo 2027 Concierge — App Overview

## What the app does

The Edgeline Concierge is a conversational assistant for the Edgeline Engineering & Innovation Expo 2027. Visitors can ask event questions in the web chat, or use WhatsApp when its Meta integration is configured. The assistant grounds event answers in the official Edgeline Expo website and organizer-provided documents indexed by the app.

The assistant supports English, Hinglish, and Marathi. It is instructed not to invent unconfirmed exhibitors, stall assignments, programme timings, ticket status, prices, or venue details. It can direct urgent medical, security, access, or booth issues to an organizer escalation tool.

## Capabilities

- Search indexed event content and return answers with source labels or URLs.
- Provide a floating chat widget that can be embedded on `edgelineexpo.com`.
- Maintain conversation state using a PostgreSQL-backed LangGraph checkpointer.
- Receive and reply to text messages through WhatsApp Cloud API when configured.
- Expose a health endpoint reporting database, Redis, and WhatsApp readiness.
- Ingest official website pages and curated documents under `data/knowledge_base/`.

The assistant does **not** access private registration records or verify visitor passes. Stall package and layout documents are planning information, not live availability data.

## Architecture

```text
Website widget / WhatsApp
          |
       FastAPI
          |
 LangGraph + Gemini
          |
 Event knowledge search
      /          \
PostgreSQL      Redis
pgvector        rate limits,
and history     WhatsApp deduplication
```

- **API and UI:** FastAPI serves the chat page, static widget assets, health checks, and webhook endpoints.
- **Agent:** LangGraph coordinates Google Gemini and the event knowledge tools.
- **Database:** PostgreSQL stores indexed content and conversation checkpoints; `pgvector`, `pg_trgm`, and `uuid-ossp` are enabled by `schema.sql`.
- **Cache:** Redis is used for rate limiting and duplicate WhatsApp message suppression.
- **Ingestion:** `etl_ingest.py` loads an allowlist of public event pages and organizer-provided Markdown source summaries.
- **Local orchestration:** Docker Compose starts PostgreSQL, Redis, the API, and optional Nginx/Certbot services.

## Main endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/` | Web chat application |
| `GET` | `/health` | Dependency health and integration readiness |
| `POST` | `/chat/web` | Web chat request and response |
| `GET` | `/webhook/whatsapp` | Meta webhook verification |
| `POST` | `/webhook/whatsapp` | Signed WhatsApp event receiver |
| `GET` | `/docs` | FastAPI OpenAPI documentation |
| `GET` | `/assets/...` | Frontend and embed widget assets |

## Run locally on Windows

1. Copy `.env.example` to `.env` and add a Google Gemini API key. Keep `.env` private; it is ignored by Git.
2. Start the database and cache:

   ```powershell
   docker compose up -d postgres redis
   ```

3. Create the Python environment and install dependencies:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

4. Index event content:

   ```powershell
   .\.venv\Scripts\python.exe .\etl_ingest.py
   ```

5. Build and start the API:

   ```powershell
   docker compose up -d --build concierge-api
   ```

Open `http://localhost:8000/` for chat and `http://localhost:8000/docs` for the API docs. To refresh only organizer-provided documents, use `etl_ingest.py --provided-documents-only`.

## Configuration

The local `.env.example` documents the supported settings. Important variables:

- `GOOGLE_API_KEY`: Gemini model access.
- `DATABASE_URL`: PostgreSQL connection string.
- `REDIS_URL`: Redis connection string.
- `WHATSAPP_VERIFY_TOKEN` and `WHATSAPP_APP_SECRET`: required for inbound webhook verification.
- `WHATSAPP_ACCESS_TOKEN` and `WHATSAPP_PHONE_NUMBER_ID`: required for outbound WhatsApp messages.
- `WHATSAPP_GRAPH_API_VERSION`: optional; defaults to `v27.0`.

For hosted deployment, set credentials in the hosting provider's secret environment settings, not in this file or in source control.

## Website embed

After the API has a public HTTPS hostname, add this to the event website:

```html
<script src="https://YOUR-CONCIERGE-HOST/assets/widget.js" defer></script>
```

The widget derives the chat iframe origin from the script URL. The `data-position="left"` attribute moves the floating launcher to the lower-left corner.

## Security and operational notes

- WhatsApp POST requests require a valid Meta `X-Hub-Signature-256` HMAC signature; webhook verification also uses the configured verify token.
- The health endpoint reports whether inbound verification and outbound sending are configured without returning credential values.
- Web chat and WhatsApp requests are rate-limited; WhatsApp message IDs are deduplicated in Redis.
- Review `.gitignore` before publishing. `.env`, virtual environments, and local VS Code settings are excluded.

## Deployment status

- The local app has been run and its `/health` endpoint returned HTTP 200.
- A Render free-tier Blueprint is present in `render.yaml`, but the service has **not** been deployed.
- The GitHub repository `ANI62/edgeline-concierge-gemini` is public and currently empty; the local source has not been pushed.
- A hosted preview needs a connected source repository, Neon PostgreSQL with the required extensions, Upstash Redis, and the Gemini key configured in Render. The free Render service sleeps when idle, so it is not suitable for time-critical expo-day availability.
