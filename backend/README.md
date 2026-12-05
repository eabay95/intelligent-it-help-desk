# FastAPI ticket API

This guide covers the FastAPI service, Supabase integration, database migrations, ticket workflows, and backend testing.

## Quick links

- [Configure Supabase](#configure-supabase)
- [Database migrations](#migrations-and-existing-tickets)
- [API endpoints](#endpoints)
- [Ticket conversations and email](#ticket-conversations-and-email)
- [Testing](#testing)

## Configure Supabase

1. Open or create a development project in the [Supabase dashboard](https://supabase.com/dashboard). Copy its project URL and publishable key into the backend and frontend environment files.
2. In the project's **Connect** dialog, use the session pooler on IPv4-only networks or the direct connection where available. Set the resulting PostgreSQL URI as `DATABASE_URL` in the backend.
3. Enable Email sign-in and registration in Supabase Auth. Configure the confirmation setting and allow the exact frontend `/login` and `/reset-password` URLs in **URL Configuration**. The default frontend origin is `http://localhost:5173`. Configure SMTP if the project needs to send confirmation or recovery email to external accounts.
4. Review the [migration](#migrations-and-existing-tickets) before applying it. Register an employee in the UI and use the [administrator procedure](#grant-technician-access) for technician access.

## Database connection

Copy `.env.example` to `.env` and fill in the values for the same Supabase project used by the frontend.

| Variable | Purpose |
| --- | --- |
| `SUPABASE_URL` | Supabase project origin, or the local Supabase API origin |
| `SUPABASE_PUBLISHABLE_KEY` | Project publishable key. The verifier uses it with the user's bearer token. |
| `DATABASE_URL` | PostgreSQL connection string from the project's **Connect** dialog |
| `DB_POOL_MODE` | `session` for direct or session-pooler connections (default). `transaction` disables client pooling and psycopg prepared statements. |
| `FRONTEND_URL` | Comma-separated browser origins |
| `ML_SERVICE_URL` | Plumber base URL, default `http://127.0.0.1:8001` |
| `ML_TIMEOUT_SECONDS` | Classifier HTTP timeout, default 2 seconds |
| `TEAM_ROUTING_JSON` | Optional object overriding category-to-team defaults, e.g. `{"Network":"Infrastructure Support"}` |

Percent-encode special characters in the database password. Use `sslmode=require` for hosted connections, or `sslmode=verify-full` with the Supabase root certificate configured through `sslrootcert`. Use a direct or session-mode connection for migrations. In a local Supabase CLI stack, use the DB URI, API URL, and publishable key displayed by `supabase status`. A standalone local PostgreSQL instance is suitable for automated tests using the test-only Auth schema fixture.

## Migrations and existing tickets

Take a reviewed backup of an existing target, inspect its `public.tickets` table for the MVP columns, and schedule the migration before starting the updated API. The migration adopts a clean database or an existing MVP `tickets` table and expects Supabase-managed `auth.users`. It stops for existing ticket RLS policies so an administrator can review them before adoption. Resolve conflicting tables or policies in a test copy first.

```powershell
uv sync --locked
uv run --env-file .env alembic upgrade head
uv run --env-file .env alembic current
uv run uvicorn main:app --reload --env-file .env
```

The migration adds profiles and provisions them for existing Auth users and future signups. It renames the old requester column to `legacy_requester_id` without changing ticket IDs or content. A new nullable UUID links tickets to profiles. Historical rows start unassigned, even if their old requester value looks like a UUID. Technicians retain access to these records. New tickets always receive the verified employee UUID from FastAPI.

If the old MVP records are in another PostgreSQL database, take an export and restore the original schema and data into a reviewed staging copy before migration. If the target already contains tickets, reconcile primary keys and ownership in staging before importing. For each historical row whose owner you can verify, run a narrowly scoped update as an administrator. The old requester text is retained for audit.

```sql
BEGIN;
UPDATE public.tickets
SET requester_id = '<confirmed employee UUID>'::uuid
WHERE id = <reviewed ticket ID>
  AND requester_id IS NULL
  AND legacy_requester_id = '<expected historical requester>'
RETURNING id, requester_id;
-- Commit only after checking the returned row.
COMMIT;
```

If rollback is needed, use the pre-migration backup and reconcile any post-migration writes first. Ticket ownership uses a restrictive foreign key, so deleting an Auth user with tickets requires a reviewed retention or reassignment procedure.

## Grant technician access

Create or invite the user in Supabase Auth, confirm their identity and address through the trusted administrator process, and copy their UUID from **Authentication → Users**. Then, as a database administrator in the SQL editor, run the following scoped update.

```sql
UPDATE public.profiles AS p
SET role = 'technician', updated_at = now()
FROM auth.users AS u
WHERE p.id = u.id
  AND p.id = '<verified user UUID>'::uuid
  AND u.email_confirmed_at IS NOT NULL
RETURNING p.id, p.role;
```

Expect exactly one row. Demote by changing the role to `employee` with a UUID-scoped administrator update. Authorization reads the current profile from PostgreSQL for each request. Sign in again or refresh the frontend to reload navigation after a role change.

## Endpoints

| Method | Path | Access |
| --- | --- | --- |
| GET | `/health` | Public process liveness |
| GET | `/auth/me` | Verified user's profile and database role |
| POST | `/tickets` | Employees, with server-assigned requester |
| GET | `/tickets` | Employees see their own tickets. Technicians see all tickets. Optional filters are `status`, `category`, and `priority`. |
| GET | `/tickets/{id}` | Owner or technician |
| PUT | `/tickets/{id}/details` | Employee owner. Updates the title and description of an Open or In Progress ticket. |
| POST | `/tickets/{id}/reopen` | Technician. Returns a Resolved ticket to Open. |
| PATCH | `/tickets/{id}` | Technicians. Accepts status, category, and priority. |
| DELETE | `/tickets/{id}` | Technician. Permanently deletes a ticket. |
| GET | `/tickets/{id}/conversation` | Employee owner or technician. Returns assignment, capabilities, and the authorized viewer's Realtime topic where available. |
| PUT | `/tickets/{id}/assignment` | Technician. Claims the ticket for the signed-in technician. |
| GET | `/tickets/{id}/messages` | Employee owner or assigned technician. Returns `{messages, has_more}` in ascending `(created_at, id)` order. Use `limit` (1–100, default 50) with either a visible `before` or `after` message UUID. |
| POST | `/tickets/{id}/messages` | Employee owner or assigned technician. Accepts `message`, optional `is_internal`, and an optional `request_id` for retries. Returns the committed message with a server-generated ID and timestamp. |

Missing or rejected bearer tokens receive HTTP 401. Unauthorized actions receive HTTP 403. The API accepts `Open`, `In Progress`, and `Resolved` as statuses. Titles and descriptions are limited to 160 and 5,000 characters.

Employee edits accept the complete title and description. Editing a resolved ticket or attempting to reopen an active ticket returns HTTP 409.

Ticket submissions and edits are saved before classification. A valid Plumber response updates the category, recommended team, model version, and any confidence score. The result applies to the title and description evaluated by the model. When classification is unavailable, a new ticket starts as `Unclassified` with General Support and an edited ticket retains its current routing. A technician's manual category selection takes precedence and clears the prior prediction metadata.

Routing defaults are Network Support, Hardware Support, Application Support, and Identity & Access Support for Network, Hardware, Software, and Account Access respectively. Other and Unclassified route to General Support.

## Ticket conversations and email

From `backend/`, apply the latest revisions to your reviewed Supabase database. `0002_ticket_conversations` creates the assignment, message, and email queue tables. `0003_message_threads` adds private notes and a retry key to the existing messages. `0004_ticket_realtime` installs private Broadcast policies and triggers when the Supabase Realtime functions and RLS are present.

```sh
uv run --env-file .env alembic upgrade head
uv run --env-file .env alembic current
```

Technicians claim tickets using **Assign to me** in the ticket details. The requester and assigned technician can exchange public replies. Assigned technicians can also write internal notes, including on assigned historical tickets awaiting a linked requester. Resolved conversations are readable. An authorized technician must reopen the ticket before either participant can add more messages. The retry key is scoped to the ticket and the authenticated sender.

### Email notifications

Set the following in `backend/.env` using your SMTP provider's connection settings, then restart FastAPI.

```dotenv
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_SECURITY=starttls
SMTP_FROM=helpdesk@example.com
SMTP_USERNAME=helpdesk@example.com
SMTP_PASSWORD=your-smtp-password
APP_URL=http://localhost:5173
```

Use `ssl` for implicit TLS or `none` with a local mail catcher. Connection settings are in `.env.example`. The worker looks up the recipient's confirmed address in `auth.users` using the server database connection. It sends to the technician for employee replies and to the requester for technician replies. Each notification contains the ticket number, title, status, sender name, sender role, and conversation link. Message contents are omitted for privacy.

The backend saves a public reply and its notification in one transaction. Internal notes are stored privately without an email notification. With SMTP configured, the worker sends queued mail and retries delivery failures. Messages and their notifications can be queued before SMTP is configured.

### Ticket attachments

Attachments are stored in the private Supabase Storage bucket
`ticket-attachments`.

The backend accepts PNG, JPEG, GIF, WebP, PDF, and plain text files.
The maximum attachment size is 10 MB.

Set these variables in `backend/.env`:

```dotenv
SUPABASE_SERVICE_ROLE_KEY=your-server-only-key
SUPABASE_STORAGE_BUCKET=ticket-attachments
ATTACHMENT_MAX_BYTES=10485760

### Private Realtime

1. Verify that migration `0004_ticket_realtime` installed its policies. In the Supabase SQL Editor, run the read-only check below. Plain PostgreSQL and projects that lack the Realtime functions use API polling.

   ```sql
   SELECT EXISTS (
       SELECT 1 FROM pg_policies WHERE schemaname = 'realtime'
       AND tablename = 'messages' AND policyname = 'helpdesk_ticket_receive'
   ) AS ticket_realtime_ready;
   ```

2. In the Supabase dashboard, disable **Allow public access** under **Realtime → Settings**. Set `VITE_TICKET_REALTIME=true` in `frontend/.env` and restart Vite. [Supabase Realtime authorization](https://supabase.com/docs/guides/realtime/authorization)
3. Use two browsers or profiles. Create a test ticket as an employee and claim it as a technician. Open both conversations, verify **Live updates**, exchange public replies, and write an internal note as the technician. Verify that the employee receives the public reply and that the note appears only in the technician's view. Resolve the ticket to check the read-only state, then reopen it as a technician.

An existing database where `0004` skipped Realtime can install it after the Realtime objects are provisioned. On a reviewed target, downgrade only to `0003_message_threads`, then upgrade to `head` again. That rolls back the Realtime integration revision while retaining persisted conversations.

For a reconnect test, disconnect one browser, send several replies from the other, then reconnect and check for all missed replies in order. With the frontend flag off, foreground polling runs every five seconds. See the [ticket conversation architecture](../docs/TICKET_CONVERSATIONS.md) for the authorization design and test coverage.

## Priority assignment

FastAPI estimates priority at submission using the title, description, and optional impact and urgency selections. The rules look for explicit English signals such as a company-wide outage, blocked work, or a near-term deadline. A clear blocking or widespread-impact signal in the text can raise the priority even when the reported urgency is Routine or the impact field is blank.

| Priority | When assigned |
| --- | --- |
| Critical | Organization-wide impact and blocked work, reported in the form or indicated by the text |
| High | Organization-wide impact, blocked work, or time-sensitive work |
| Low | Individual and Routine, or text that explicitly says the issue can wait with individual or unspecified impact |
| Medium | All other reports |

The ticket response includes `needs_priority_review`, which is true for Open or In Progress tickets whose current priority is High or Critical. The dashboard displays the flag and can filter for it. A technician can override the priority, and resolving the ticket clears the flag. Existing tickets use their stored priority for this flag.

### Labeled evaluation

The evaluation uses text alone because neither source provides this app's impact and urgency selections. Console AI contributes 500 synthetic tickets with title and description. Its `Urgent` label maps to Critical. The Mendeley v3 export contributes 347 labeled Ticket and HD Service records, using the first available public reporter comment as the description. `Lowest` maps to Low, and `Highest` and `Blocker` map to Critical. Unlabeled records and private comments are excluded. [Pinned Console AI release](https://huggingface.co/datasets/Console-AI/IT-helpdesk-synthetic-tickets/tree/165693849d955c6da4c00bc8be8e541afec0514e) · [Mendeley v3 release](https://data.mendeley.com/datasets/btm76zndnt/3)

| Dataset | Exact agreement | Previous rules with no form inputs | Macro F1 | High/Critical review precision | High/Critical review recall |
| --- | ---: | ---: | ---: | ---: | ---: |
| Console AI synthetic | 295/500 (59.0%) | 293/500 (58.6%) | 0.276 | 3/4 (75.0%) | 3/203 (1.5%) |
| Mendeley operational | 149/347 (42.9%) | 149/347 (42.9%) | 0.154 | 3/4 (75.0%) | 3/189 (1.6%) |

The previous rules assigned Medium when form inputs were absent. The new text rules missed most cases labeled High or Critical and predicted zero Critical tickets on these two samples. Each precision estimate is based on four flags. The Mendeley comment can come from later in the issue thread, and the source labels reflect a different workflow. These exploratory results measure agreement with the mapped labels. The reported impact and urgency are important for consistent triage, and the combined workflow is covered by API tests.

To reproduce the evaluation, place Console AI's `tickets.csv` and the Mendeley `issues.csv` and `sample_utterances.csv` in local directories. Run from `backend/`. The script prints a confusion matrix and aggregate metrics for each source.

```sh
uv run python -m scripts.evaluate_priority --console path/to/tickets.csv --mendeley path/to/mendeley
```

## Security model

FastAPI verifies each access token online at the configured project's Supabase Auth user endpoint. Supabase handles verification with the project's signing configuration. FastAPI uses the verified UUID and the database-backed role, ignoring user-editable metadata for permissions. An Auth provider outage returns HTTP 503. RLS allows authenticated Data API users to read their own profile and tickets, and technicians to read all tickets. Data API writes are revoked for both user roles. Technician changes go through FastAPI so routing and prediction metadata update together.

The direct SQLAlchemy connection does not attach the user's JWT to the database transaction. A Supabase owner connection can bypass RLS, so FastAPI enforces all ownership and role checks itself. Keep the database URI server-side and use a least-privilege runtime database role before hosting. Auth verification adds a network dependency to protected requests. Session logout clears the local session and revokes its refresh token. An issued access token may remain valid until expiration.

## Testing

The root `compose.yaml` can supply standalone PostgreSQL for the optional database tests. Copy the root `.env.example` to `.env`, choose a local password, and run `docker compose up -d --wait postgres` from the root.

`uv run pytest` uses mocked Auth and temporary SQLite files. Set `TEST_DATABASE_URL` to a dedicated PostgreSQL test database to run the same ticket suite there. It creates and drops unique schemas. Set `TEST_MIGRATION_DATABASE_URL` to a local disposable PostgreSQL admin database for the migration suite. The role must be able to create and drop databases, and the instance must have `anon` and `authenticated` roles:

```sql
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
```

Migration tests simulate Supabase's Auth schema in disposable databases. Set `TEST_ML_SERVICE_URL` to a running local Plumber instance with a trained model for the live classifier test. Use test-only database connections.

## End-to-end workflow and model evaluation

The end-to-end ticket workflow is covered by automated tests:

1. An employee creates a ticket.
2. The classifier returns a category and confidence.
3. The backend assigns the recommended support team.
4. A technician claims the ticket.
5. The employee and technician exchange messages.
6. The technician resolves and can reopen the ticket.

The active `tfidf-nb-v1` model achieved 71.99% accuracy and 0.6704 macro F1 on the published test split. On the synthetic routing scenarios, it correctly classified 7 of 20 scenarios.

The R classifier API tests run in CI when the trained model artifact and R dependencies are available. Local end-to-end tests use a mocked classifier so backend workflow tests remain deterministic.

The model predicts ticket category only. Priority is calculated by backend impact and urgency rules. The current evaluation is not an independent production benchmark, and VPN, Wi-Fi, DNS, and identity-related tickets remain difficult for the model.

## Classification feedback

Technicians can correct a model classification through `PATCH /tickets/{ticket_id}`. When the category changes, the API preserves the original category, model version, confidence, reviewer identity, and review timestamp in the `classification_feedback` table. The deployed model is not changed by a correction.

The feedback endpoints are restricted to technicians:

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/feedback` | List classification feedback records |
| `GET` | `/feedback/summary` | Return reviewed accuracy and correction counts |
| `POST` | `/feedback/tickets/{ticket_id}/review` | Record that a model prediction was correct |
| `PATCH` | `/feedback/{feedback_id}/approve` | Approve a correction for export |
| `GET` | `/feedback/export` | Download approved corrections as CSV |

Unapproved corrections are excluded from the CSV export. Exported records receive an `exported_at` timestamp. The reviewed accuracy is calculated from explicit correct reviews and recorded corrections; these records are evaluation data only and never automatically retrain or replace the deployed R model.
