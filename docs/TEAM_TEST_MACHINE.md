# Running Project 360 on a team test machine

Use this when testers cannot use Codespaces. One office laptop or desktop runs the application in Docker, and
testers open it in their browser over the office network or VPN. Nothing is hosted in the cloud, and every
integration stays in mock mode. Each copy is three containers: `db` (PostgreSQL), `backend` (the API) and
`frontend` (nginx, which serves the UI and passes `/api` to the API); only `frontend` is published on a port. Use demo data and the invented test files only.

## What the machine needs

- Docker Desktop (Windows or Mac) or Docker Engine with the Compose plugin (Linux).
- Git, and read access to the repository.
- At least 8 GB of memory and 10 GB of free disk. Each copy of the app uses about 1 GB of memory.
- To stay switched on and awake while testers work.

## First set-up (once)

```bash
git clone https://github.com/narayanaseelam1gmailcom/Project360.git
cd Project360
cp .env.example .env
```

Open `.env` and set `JWT_SECRET` to a random string of at least 32 characters. Leave everything else as it is:
`SEED_DEMO=true` loads the demo data, and the `*_MODE=mock` settings keep Zoho and accounting simulated.

## Option A: one shared copy

```bash
docker compose up -d --build
```

Testers open `http://<machine IP>:8000`. On Windows, find the IP with `ipconfig`; on Mac or Linux, with
`ip addr` or System Settings → Network.

Everyone shares one database, so one person's uploads and sign-offs change what others see. Use this copy for
the joint end-to-end test and for demos.

## Option B: one copy per test team

Each copy has its own name, port and database. Together they need about 3 GB of memory.

macOS or Linux:

```bash
APP_PORT=8001 docker compose -p p360-team-a up -d --build
APP_PORT=8002 docker compose -p p360-team-b up -d
APP_PORT=8003 docker compose -p p360-team-c up -d
```

Windows PowerShell:

```powershell
$env:APP_PORT=8001; docker compose -p p360-team-a up -d --build
$env:APP_PORT=8002; docker compose -p p360-team-b up -d
$env:APP_PORT=8003; docker compose -p p360-team-c up -d
```

| Team | Address |
| --- | --- |
| Team A: SOWs and forecasts | `http://<machine IP>:8001` |
| Team B: Timesheets | `http://<machine IP>:8002` |
| Team C: Billing and finance | `http://<machine IP>:8003` |

## Everyday tasks

| Task | Command (add `-p p360-team-a` and so on for Option B) |
| --- | --- |
| Start fresh demo data | `docker compose down -v`, then `docker compose up -d` |
| Stop without losing data | `docker compose stop` |
| Start again | `docker compose start` |
| Install the latest code | `git pull`, then `docker compose up -d --build` |
| See the logs | `docker compose logs -f backend` (API) or `docker compose logs -f frontend` (web server) |
| See what is running | `docker compose ls` |

`down -v` deletes that copy's database, which is how a team gets fresh demo data before a test cycle. On
PowerShell, set `$env:APP_PORT` again before `up` for Option B.

## If testers cannot open the page

1. On the machine itself, open `http://localhost:8000` (or the team's port). If that fails, run
   `docker compose ps` (all three containers should be `healthy` or `running`) and
   `docker compose logs backend`, and look at the last lines.
2. If it works on the machine but not for testers, allow the port through the firewall. On Windows, allow
   Docker Desktop when it asks, or add an inbound rule for ports 8000 to 8003.
3. Check that testers are on the office network or VPN. Do not expose these ports to the internet: the test
   machine is not hardened for that.

## Logins

The demo users are in the test plan. Their password is `DEMO_PASSWORD` in the `.env` file next to `docker-compose.yml`:
set it before the first start. The test plan and walkthroughs use `Project360!`, so a test machine can use that value.
If it is missing, the backend stops at start-up with a message asking for it.
