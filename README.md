# AI-powered CRM backend

Django REST API for a multi-agent CRM assistant. A customer inquiry creates a contact and lead, runs lead qualification and email drafting, and waits for a human to approve delivery. Support and analytics agents use the same structured-output service.

## Local setup

Install Python 3.12, then run in PowerShell from this directory.

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    Copy-Item .env.example .env
    .\.venv\Scripts\python.exe manage.py migrate
    .\.venv\Scripts\python.exe manage.py createsuperuser
    .\.venv\Scripts\python.exe manage.py runserver

The API is at http://127.0.0.1:8000/api/ and health is at /health/. Local defaults use SQLite, deterministic demo agents, synchronous tasks and console email. Demo mode requires no API key. The default console email backend sends no external email.

## Try the workflow

Obtain a JWT using the username and password created above.

    $token = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/auth/token/ -ContentType application/json -Body '{"username":"YOUR_USER","password":"YOUR_PASSWORD"}'
    $headers = @{ Authorization = "Bearer $($token.access)"; "Idempotency-Key" = "inquiry-001" }
    $body = @{ name = "Sam"; email = "sam@example.com"; company = "Acme"; inquiry = "We need enterprise pricing." } | ConvertTo-Json
    $run = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/inquiries/ -Headers $headers -ContentType application/json -Body $body
    $run
    $draft = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/drafts/$($run.draft_id)/" -Headers $headers
    $draft
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/drafts/$($draft.id)/approve/" -Headers $headers

Approval queues delivery. The default console backend prints the message in the server console. Reusing the same idempotency key and payload returns the existing workflow. A different payload returns 409. When using a worker, poll the workflow until it completes.

## API

All CRM routes require a Bearer access token. Refresh it at POST /api/auth/refresh/ with a refresh token.

- /api/contacts/, /api/leads/, /api/tickets/ support list, create, retrieve, update and delete.
- POST /api/inquiries/ creates and processes an inquiry.
- /api/workflows/ exposes workflow status. POST /api/workflows/{id}/retry/ retries failed or queued runs.
- /api/drafts/ lists and retrieves drafts. PATCH /api/drafts/{id}/ edits pending drafts. POST /api/drafts/{id}/approve/ authorizes delivery.
- POST /api/drafts/{id}/retry/ requires {"delivery_verified": true} after checking the previous delivery.
- POST /api/tickets/{id}/draft_reply/ creates a support draft using the owner's knowledge documents.
- POST /api/knowledge/ accepts a title and text content, chunks and embeds it. Documents can be listed, retrieved and deleted.
- POST /api/reports/analytics/ returns metrics and an AI summary.
- /api/activities/ records workflow events, agent usage and approvals.
- POST /api/contacts/{id}/sync/ explicitly syncs a contact to HubSpot.

Records are scoped to the authenticated user. A workflow uses a deterministic coordinator with specialized lead, email, support and analytics agents. OpenAI mode uses structured responses and embeddings. PostgreSQL with pgvector provides vector retrieval; SQLite uses an in-process similarity calculation for local development.

## PostgreSQL and background jobs

    docker compose up --build
    docker compose exec web python manage.py createsuperuser

The Compose setup runs PostgreSQL with pgvector, Redis, the API and a Celery worker. The database volume persists across restarts. The worker can start before migrations finish, so wait for the web service to become healthy before submitting requests.

## External services

Set AI_MODE=openai and OPENAI_API_KEY in .env to use OpenAI. OPENAI_MODEL and OPENAI_EMBEDDING_MODEL are configurable. The embedding model must support 1536 dimensions. Documents must be re-ingested after switching embedding models.

For Gmail SMTP, set EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD and DEFAULT_FROM_EMAIL. Use an account-authorized SMTP credential. Sending occurs only after approval. Set HUBSPOT_ACCESS_TOKEN to a private app token with contact read/write access to enable explicit contact sync.

## Verification and deployment

### Render development demo

For a low-traffic demo, use a Render Free Python web service and a Neon Free PostgreSQL database with pgvector. Render's free web service sleeps when idle. A dedicated Celery worker and Jenkins are not included in this setup. Keep Jenkins local and use synchronous tasks for the demo.

Create a Neon project, then create a Render web service from this repository on the **Free** compute plan. Use these commands in the Render service settings:

| Setting | Value |
| --- | --- |
| Build command | `pip install -r requirements.txt` |
| Start command | `python manage.py migrate --noinput && gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 1 --threads 2` |
| Health check path | `/health/` |

Set `DATABASE_URL` to the Neon PostgreSQL connection string, `AI_MODE` to `demo`, and `CELERY_TASK_ALWAYS_EAGER` to `true` in the service environment. The initial migration enables pgvector. Use the project's production deployment settings before making the service public. The local defaults are intended for development.

Render Free and Neon Free have usage limits. Check the selected plans before deploying. The demo uses the console email backend and does not send external email.

### Local verification

    .\.venv\Scripts\python.exe manage.py test
    .\.venv\Scripts\python.exe manage.py check

The included Compose configuration is for local development. Before public deployment, configure a strong secret, allowed hosts, HTTPS, managed credentials, database backups, monitoring and a real email provider. The single HubSpot credential is shared by this deployment, so configure separate deployments or add per-tenant OAuth before serving multiple organizations. Rate limiting uses Django's local cache by default. Configure a shared cache across instances. Review delivery failures before retrying because a provider may have accepted a message even if the response was lost.
