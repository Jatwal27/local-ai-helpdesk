# Help Desk v2 (`local-ai-helpdesk`)

## 1. What It Is
A minimal, single-operator ITIL help desk board built with FastAPI, SQLite, vanilla HTML/CSS/JS, FastMCP, and the official OpenAI Python SDK pointed at a local LM Studio server. It queues inbound tickets, runs sequential local AI triage with read-only public KB retrieval, flags prompt-injection attempts, drafts replies for manual copy/send, and keeps an internal audit log.

## 2. How It Works
- Tickets enter **Unprocessed Inbound** (`status = 'UNPROCESSED'`) with UUID-based `TCK-<HEX>` IDs.
- Clicking **AI Triage Queue** processes tickets **one at a time** (`_triage_lock` prevents duplicate GPU jobs).
- Before any KB read or LLM call, `ai_service.py` strips HTML/control characters, truncates bodies to 4,000 characters, and screens for prompt injection.
  - **Injection match**: skips MCP reads, leaves `draft_reply` empty, sets `injection_flag=True`, and logs `injection_flagged`.
  - **Clean ticket**: retrieves snippets from `kb/public/` via `mcp_server.py` (never `kb/restricted/`), wraps ticket data in `<ticket_data>...</ticket_data>`, and requests strict `json_schema` output matching `TicketResult`.
  - **Offline/error**: keeps `status = 'UNPROCESSED'` with `processed_via = 'offline_fallback'` so the ticket stays retryable on the next batch.
- Operators open **Details** to copy/edit the **Draft Email Reply**, log **Mark Sent** (`reply_marked_sent` in `audit_logs`), or append **Internal Tech Notes**.

![Kanban Board Screenshot](docs/screenshot-board.png)
*Placeholder: Kanban board showing Unprocessed, Active Service Desk, Resolved, and GPU status dot.*

![Ticket Detail Screenshot](docs/screenshot-detail.png)
*Placeholder: Ticket detail modal showing Draft Email Reply, MCP citation pills, and Internal Tech Notes.*

## 3. Local Setup
1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and fill in your values:
   - `LM_LINK_URL` (e.g. `http://localhost:1234/v1`)
   - `LM_MODEL_NAME` (e.g. `google/gemma-4-12b-qat`)
   - `LM_API_TOKEN` (default `lm-studio`)
   - `ADMIN_PASSWORD` (required for `/api/column/{status}/clear` and `/api/audit-logs`)
   - `MCP_ALLOWED_DIR=kb/public`
3. In **LM Studio**, load your model and configure:
   - **Enable Thinking**: **Off** (keeps structured JSON concise and avoids hitting `max_tokens=800`).
   - **Parallel Slots (`n_slots`)**: **1** (matches sequential triage on 12GB VRAM / 16GB RAM).
4. Start the server:
   ```bash
   uvicorn app:app --reload
   ```
5. Open `http://127.0.0.1:8000`. The header GPU status dot polls `/api/health/ai` every 60s (click it to refresh immediately).

## 4. Scope Tradeoffs
- **Single-operator Tailscale-only tool**: No user registration, RBAC, or wildcard CORS. `ADMIN_PASSWORD` Bearer auth gates destructive column clears and `/api/audit-logs`.
- **Outbound SMTP deferred**: There is no customer portal or two-way chat. Operators copy the draft reply and click **Mark Sent**, which records `reply_marked_sent` in `audit_logs` without claiming email was sent.
- **In-process KB calls + FastMCP server**: Web triage imports `mcp_server.py`'s path-scoped `search_docs` and `get_sop` functions directly in-process to avoid extra local RPC overhead, while `mcp_server.py` also exposes those same read-only tools over FastMCP for external MCP clients.
- **Fresh local stack only**: No React, Vite, Postgres, Redis, Celery, or Alembic. SQLite runs locally (or on `/data/tickets.db` in Docker).
