# Intelligent IT Help Desk

Employees submit IT support tickets and track their progress. Technicians filter the queue by category, priority, or status and update tickets as they work on them. The app uses Supabase for sign-in and ticket storage.

## Live demo

The deployed application is available at [intelligent-it-help-desk.netlify.app](https://intelligent-it-help-desk.netlify.app/).

Use the live site to review the employee portal and technician dashboard. For local development, follow the setup and run instructions below.

## Documentation map

| Document | Covers |
| --- | --- |
| [Backend guide](backend/README.md) | Supabase, database migrations, API endpoints, security, email, Realtime, and backend testing |
| [Frontend guide](frontend/README.md) | Frontend environment variables, local development, user workflows, and frontend testing |
| [Classifier guide](ml-r/README.md) | R model training, the Plumber API, evaluation, and model selection |

The sections below are the quickest path to running the complete application locally.

## First-time setup

1. Install Node.js 22.12+ or 24, Python 3.14, and `uv`.
2. Create a Supabase development project and enable email sign-in. Follow the [Supabase setup guide](backend/README.md#configure-supabase).
3. If the `.env` files are missing, copy `backend/.env.example` to `backend/.env` and `frontend/.env.example` to `frontend/.env`. Set the Supabase project URL and publishable key in both files. Put the PostgreSQL connection string in `backend/.env` as `DATABASE_URL`.

From the repository root, install the dependencies and apply the database migration. If your database already has tickets, review the [migration guide](backend/README.md#migrations-and-existing-tickets) before running `alembic upgrade head`.

```sh
cd frontend
npm ci
cd ../backend
uv sync --locked
uv run --env-file .env alembic upgrade head
```

## Run locally

### Quick Start (Windows)

After first-time setup, install R with the runtime packages in the [classifier setup guide](ml-r/README.md#train-and-run) and make sure the existing model artifact is available. The launcher checks for Node.js, npm, `uv`, Rscript, installed dependencies, and both application `.env` files before starting.

From the repository root in PowerShell, run the following.

```powershell
.\start.ps1
```

Use `-OpenBrowser` to open the employee login page once the stack is ready, or `-Help` to see usage. You can also call each script by its full path from another directory. To stop the processes started by the launcher, run the following.

```powershell
.\stop.ps1
```

| Service | Local address |
| --- | --- |
| React login | [http://localhost:5174/login](http://localhost:5174/login) |
| FastAPI | [http://127.0.0.1:8000](http://127.0.0.1:8000) · [API docs](http://127.0.0.1:8000/docs) |
| R Plumber | [http://127.0.0.1:8001](http://127.0.0.1:8001) · [API docs](http://127.0.0.1:8001/__docs__/) |

The launcher uses `backend/.env` and `frontend/.env` and inherits `MODEL_PATH` and `R_LIBS_USER` from your shell. Keep `http://localhost:5174` in the backend's `FRONTEND_URL` and configure the matching login and password reset URLs in Supabase. The frontend API URL and backend ML service URL should point to the local ports above. [Frontend origin and redirect setup](frontend/README.md#setup-and-run)

The launcher prints a `.run/<run-id>/` log directory with separate `plumber`, `backend`, and `frontend` logs and error logs. If a port is occupied, use the already-running service or stop it from its original terminal before retrying the launcher. If Rscript is missing from `PATH` and `Program Files\R`, pass `-RscriptPath 'C:\path\to\Rscript.exe'` or set `RSCRIPT_PATH`. If PowerShell blocks local scripts, `Set-ExecutionPolicy -Scope Process RemoteSigned` permits them for the current terminal where policy allows.

### Start services manually

Open two terminals from the repository root and keep both running.

**Terminal 1 — Backend**

```sh
cd backend
uv run uvicorn main:app --reload --env-file .env
```

The API runs at [http://127.0.0.1:8000](http://127.0.0.1:8000). On Windows, if `uv` is unavailable and `backend/.venv` already exists, run `.\.venv\Scripts\python.exe -m uvicorn main:app --reload --env-file .env` from `backend/`.

**Terminal 2 — Frontend**

```sh
cd frontend
npm run dev
```

Open [http://localhost:5173/login](http://localhost:5173/login). In PowerShell, use `npm.cmd` if script execution blocks `npm`. If port 5173 is occupied, follow the [alternate port setup](frontend/README.md#setup-and-run).

## Sign in and try the dashboard

1. Register or sign in as an employee. Submit a ticket from the **Employee Portal**, then sign out. For a priority review example, select **Organization** impact and **Blocked** urgency when submitting.
2. On the same login page, sign in with a technician account. The app opens the **Technician Dashboard** at `/technician`.
3. Find the ticket in the queue. Use **Needs priority review** to show open and in-progress High or Critical tickets. Open the ticket and choose **Mark in progress** or **Resolve ticket**. The employee can see the new status in their portal.
4. Back in the **Employee Portal**, click a ticket title to view its details. Use **Edit ticket** to update the title and description of an active ticket. The classifier uses the latest details to update automatic category and team recommendations. If the issue persists after resolution, a technician can choose **Reopen ticket** to restore messaging.

To set up a technician account, register a separate account and confirm its email. A Supabase administrator can copy its UUID from **Authentication → Users** and run the role update in the **SQL Editor**. Sign out and back in after the update. [Grant technician access](backend/README.md#grant-technician-access)

The backend estimates priority from ticket text and the reported impact and urgency. [Priority rules and evaluation](backend/README.md#priority-assignment)

## Ticket chat and email

Open a ticket as a technician and click **Assign to me** in **Conversation**. The ticket owner and assigned technician can then exchange replies. The technician can also write private **Internal notes**. Resolved tickets keep their history and accept new messages after a technician reopens them.

Apply the latest database migrations for persistent chat. Private Supabase Realtime provides immediate updates when enabled, and the panel checks the API periodically during a disconnect. Each public reply queues an email to the other participant. [Chat, Realtime, and email setup](backend/README.md#ticket-conversations-and-email)

## Optional ticket classifier

The dashboard works with the R classifier offline. New tickets start as **Unclassified**, and technicians can assign a category manually.

To enable automated classification and team recommendations, install R 4.4+ and the packages in the [classifier setup guide](ml-r/README.md#train-and-run). From `ml-r/`, run `Rscript train.R` if the model artifact is missing, then start Plumber with `Rscript run.R`. Naive Bayes serves predictions, and logistic regression is retained for evaluation. See the [ML evaluation](ml-r/evaluation/model-decision.md) for current limitations.

## Testing

- `backend/` — `uv run pytest`
- `frontend/` — `npm test`, `npm run lint`, and `npm run build`
- `ml-r/` — `Rscript test.R` and, with Plumber running, `Rscript test-api.R`
- Windows launcher — `.\tests\windows-stack.test.ps1` runs an isolated stack on temporary loopback ports.

The root [Compose file](compose.yaml) can start standalone PostgreSQL for optional database tests.

## Project structure

| Directory | What it contains |
| --- | --- |
| `frontend/` | React and Vite employee portal, technician dashboard, and frontend tests |
| `backend/` | FastAPI, SQLAlchemy, Supabase integration, Alembic migrations, and backend tests |
| `ml-r/` | R ticket classifier, Plumber API, evaluation, and tests |
| `infra/` | Terraform configuration for AWS |
| `docs/` | Project planning and technical notes |
| `tests/` | Windows stack integration test |
