# NEXUS RFID INTELLIGENCE API

FastAPI service for tenant-scoped warehouses, RFID reads, inventory sessions, alerts, and audit logs. It reads `DATABASE_URL` from `backend/.env` and connects to PostgreSQL database `nexus_rfid_db`.

Python 3.11 or newer is required. Run the commands below in Windows PowerShell from any directory.

## Database

Apply `database/schema.sql` once before starting the API:

```powershell
$env:PGPASSWORD = "Nexus2026!"
psql -U postgres -h localhost -p 5432 -c "CREATE DATABASE nexus_rfid_db;"
psql -U postgres -h localhost -p 5432 -d nexus_rfid_db -f C:\Users\moham\nexus-rfid-intelligence\database\schema.sql
```

`CREATE DATABASE` fails if `nexus_rfid_db` already exists. Keep the existing database and run only the schema command in that case.

## Run the API

```powershell
Set-Location C:\Users\moham\nexus-rfid-intelligence\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item -Path .env.example -Destination .env -Force
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

If PowerShell blocks the virtual environment script, allow it for the current process and activate again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Interactive docs: http://127.0.0.1:8000/docs

## Requests

`/health` does not use a tenant header. `/tenants` lists every tenant, or one tenant when `X-Tenant-Id` is sent. Every other route requires the header.

Demo tenant from the schema seed: `11111111-1111-4111-8111-111111111111`.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/items -Headers @{"X-Tenant-Id"="11111111-1111-4111-8111-111111111111"}
```

`POST /reads` stores a raw read for a reader that already belongs to the tenant, then updates `items.last_seen_at`. A known tag also writes a `business_events` row. An unknown EPC, a cross-warehouse sighting, or an exit with no approved exit order writes an `alerts` row. Reads and new inventory sessions are appended to `audit_logs`.
