# Edgeline Expo 2027 Concierge

Full-stack FastAPI, PostgreSQL (`pgvector` + `pg_trgm`), Redis, LangGraph, and Google Gemini concierge. Event information is indexed from [edgelineexpo.com](https://edgelineexpo.com/) and organizer-provided documents in `data/knowledge_base/`.

## Quick Start on Windows

1. Add your Google Gemini API key to `.env`.
2. Start PostgreSQL and Redis:
   ```powershell
   docker compose up -d postgres redis
   ```
3. Create and activate a virtual environment, then install dependencies:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
4. Fetch and index the official website and organizer-provided content:
   ```powershell
   .\.venv\Scripts\python.exe .\etl_ingest.py
   ```
   The sync reads a fixed allowlist of public Edgeline Expo pages and the curated organizer-provided documents in `data/knowledge_base/`, creates embeddings, and replaces the previous knowledge index. PDF facts are attributed to their source documents; layout and package details are treated as planning information that requires organizer confirmation. It does not submit forms or fetch visitor accounts. It also removes the old fabricated sample exhibitors, sessions, and visitor-pass records.
   To update only those documents without refreshing the official site, run:
   ```powershell
   .\.venv\Scripts\python.exe .\etl_ingest.py --provided-documents-only
   ```
5. Build and start the API and frontend:
   ```powershell
   docker compose up -d --build concierge-api
   ```
6. Open:
   - Web concierge: `http://localhost:8000/`
   - API docs: `http://localhost:8000/docs`

Run the ETL again to refresh the indexed content after the official website changes. Refreshing requires internet access and a valid Gemini API key. The app does not verify private visitor registrations or pass status.

## Embed the concierge on the event website

After the concierge is deployed at a public HTTPS hostname, add this script tag to the website's shared footer or custom HTML area, replacing the hostname with the URL assigned by the hosting provider:

```html
<script src="https://<concierge-hostname>/assets/widget.js" defer></script>
```

It adds a floating chat launcher at the lower-right corner. The launcher opens the hosted concierge in an iframe; `data-position="left"` can move it to the lower-left. The Nginx deployment config allows framing from `edgelineexpo.com` and `www.edgelineexpo.com`; the Render Blueprint serves the app directly and does not use Nginx. Use the actual public HTTPS hostname; `localhost` only works for local development.

## Free preview deployment

The `render.yaml` Blueprint defines a free Render web service with one worker. To keep vector data beyond Render's 30-day free Postgres lifetime, use an external Neon Postgres database with the `vector` extension and an Upstash Redis-compatible URL. Enter `GOOGLE_API_KEY`, `DATABASE_URL`, and `REDIS_URL` in Render's environment settings; do not commit them.

Connect this repository to Render and deploy the Blueprint to receive an HTTPS `onrender.com` URL. Run `schema.sql` against Neon, then run `etl_ingest.py` with the remote `DATABASE_URL` and `GOOGLE_API_KEY` to load the knowledge index. The widget script URL is `<render-url>/assets/widget.js`.

Render's free web service spins down after 15 minutes without traffic and can take about a minute to wake. This is suitable for a preview, not a time-critical public event deployment. Use an always-on plan for expo-day reliability. Render Postgres on the free plan expires after 30 days; this configuration intentionally uses Neon instead.

## WhatsApp Cloud API

Configure `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, and `WHATSAPP_APP_SECRET` in `.env`. The app secret is used to validate Meta's `X-Hub-Signature-256` header; inbound webhook requests are rejected if signature verification is not configured. The Graph API version defaults to `v27.0` and can be overridden with `WHATSAPP_GRAPH_API_VERSION`.

In Meta's WhatsApp webhook settings, use `https://concierge.edgelineexpo.in/webhook/whatsapp`, enter the same verify token, and subscribe to the `messages` field. The hostname must resolve publicly to this server, ports 80/443 must be reachable, and its TLS certificate must be installed before starting Nginx. Restart/recreate the API after changing `.env` so the container loads the new values. The health endpoint reports whether inbound verification and outbound sending are configured without exposing credentials.

Never commit `.env` or paste credentials into chat. `.dockerignore` excludes `.env` from the application image build context.

## Source-data behavior

- The concierge uses the official site and indexed organizer-provided documents for event details, visitor guidance, stall packages, and layout information. Search results identify their source.
- Unconfirmed exhibitors and programme timings are not invented. If the site says details are provisional or pending confirmation, the concierge preserves that status.
- Organizer-provided package and layout information is not a live availability feed and must not be presented as confirmed current availability.
- The sync fails explicitly if an allowlisted source page cannot be fetched or indexed, rather than silently presenting an outdated partial refresh.
