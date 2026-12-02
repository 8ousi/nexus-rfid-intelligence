# NEXUS RFID INTELLIGENCE

منصة ذكية لمتابعة قراءات RFID، إدارة التنبيهات، جلسات الجرد، وسجل التدقيق مع دعم تعدد المستأجرين (`X-Tenant-Id`).

## البنية الأساسية للمشروع

* `backend/`: تطبيق FastAPI مع اتصال قاعدة البيانات PostgreSQL (`psycopg2`) واختبارات `pytest`.
* `database/schema.sql`: مخطط قاعدة البيانات والجداول الأساسية.
* `index.html`: لوحة تحكم تفاعلية بالعربية لمحاكاة القراءات وعرض القطع والتنبيهات.

## طريقة التشغيل (Windows PowerShell)

### 1. تشغيل الـ Backend
```powershell
cd C:\Users\moham\nexus-rfid-intelligence\backend
.\venv\Scripts\uvicorn.exe app.main:app --reload --host 127.0.0.1 --port 8000


## Observability & Operations

* **Backend (port 8000):** FastAPI service emitting `X-Request-Id` and `X-Process-Time` headers, logging PostgreSQL errors and slow/5xx requests, and tested via `pytest`.
* **Frontend (port 3000):** Single-file operational dashboard (`index.html`) showing live `Latency`, request IDs on errors, alert breakdown by `alert_type`, filters, session controls, and audit logs.
* **Orchestration & Checks:** Use `.\start.ps1`, `.\restart.ps1`, and `.\check_all.ps1` (including `-MutateTest`).


## Quick Runbook & API Endpoints

* **Ports:** Backend API on `http://127.0.0.1:8000` (FastAPI + PostgreSQL) and Dashboard on `http://127.0.0.1:3000`.
* **Core Endpoints:** `GET /health`, `GET /items`, `GET /alerts`, `GET /inventory/sessions`, `GET /audit-logs`, `POST /reads`, `POST /inventory/sessions`.
* **Verification:** Run `.\backend\venv\Scripts\pytest.exe ".\backend\tests" -q` and `.\check_all.ps1 -MutateTest`.
