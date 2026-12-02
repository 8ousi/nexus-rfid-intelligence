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
