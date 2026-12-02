"""NEXUS RFID INTELLIGENCE HTTP API."""

from __future__ import annotations
from fastapi.middleware.cors import CORSMiddleware

import json
import logging
import os
from time import perf_counter
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

import psycopg2
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from psycopg2.extensions import connection as PgConnection
from psycopg2.extras import Json
from pydantic import BaseModel, Field, field_validator

from app.db import connect, execute, execute_returning, fetch_all, fetch_one, get_conn

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("nexus_rfid")

app = FastAPI(
    title="NEXUS RFID INTELLIGENCE",
    version="1.0.0",
    description=(
        "Multi-tenant RFID operations. Send header X-Tenant-Id on every route "
        "except /health. /tenants accepts the header as an optional filter."
    ),
)
cors_raw = os.getenv("CORS_ORIGINS", "*").strip()
allowed_origins = ["*"] if cors_raw == "*" or not cors_raw else [o.strip() for o in cors_raw.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)



# --- Observability Middleware ---
@app.middleware("http")
async def observability_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
    start = perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        elapsed_ms = round((perf_counter() - start) * 1000, 2)
        logger.exception("Unhandled error on %s %s (req_id=%s, elapsed_ms=%s)", request.method, request.url.path, request_id, elapsed_ms)
        raise
    elapsed_ms = round((perf_counter() - start) * 1000, 2)
    response.headers["X-Request-Id"] = request_id
    response.headers["X-Process-Time"] = f"{elapsed_ms}ms"
    if response.status_code >= 500 or elapsed_ms >= 1000:
        logger.warning("%s %s -> %s (req_id=%s, elapsed_ms=%s)", request.method, request.url.path, response.status_code, request_id, elapsed_ms)
    return response
Conn = Annotated[PgConnection, Depends(get_conn)]
ITEM_STATUSES = (
    "in_stock",
    "in_transit",
    "reserved",
    "staged",
    "exited",
    "missing",
    "quarantined",
    "retired",
)
MOVABLE_STATUSES = ("in_stock", "in_transit", "reserved", "staged")


def jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value



def require_api_key(x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None) -> None:
    expected = os.getenv("NEXUS_API_KEY", "").strip()
    if not expected:
        return
    if not x_api_key or x_api_key != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


def require_tenant(
    conn: Conn,
    x_tenant_id: Annotated[UUID, Header(alias="X-Tenant-Id")],
    _: Annotated[None, Depends(require_api_key)],
) -> UUID:
    row = fetch_one(conn, "SELECT id FROM tenants WHERE id = %s", (x_tenant_id,))
    if row is None:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return x_tenant_id


def optional_tenant(
    x_tenant_id: Annotated[UUID | None, Header(alias="X-Tenant-Id")] = None,
) -> UUID | None:
    return x_tenant_id


TenantId = Annotated[UUID, Depends(require_tenant)]


class TenantOut(BaseModel):
    id: UUID
    name: str
    plan_type: str
    status: str
    created_at: datetime


class WarehouseOut(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    location: str
    timezone: str


class ZoneOut(BaseModel):
    id: UUID
    tenant_id: UUID
    warehouse_id: UUID
    code: str
    name: str
    zone_type: str


class ProductOut(BaseModel):
    id: UUID
    tenant_id: UUID
    sku: str
    name: str
    category: str
    unit_type: str
    created_at: datetime


class ItemOut(BaseModel):
    id: UUID
    tenant_id: UUID
    product_id: UUID
    warehouse_id: UUID
    current_zone_id: UUID | None
    parent_item_id: UUID | None
    serial_number: str | None
    packaging_level: str
    status: str
    last_seen_at: datetime | None


class TagOut(BaseModel):
    id: UUID
    tenant_id: UUID
    epc: str
    item_id: UUID | None
    tag_status: str
    assigned_at: datetime | None


class InventorySessionOut(BaseModel):
    id: UUID
    tenant_id: UUID
    warehouse_id: UUID
    zone_id: UUID
    started_by: UUID
    status: str
    expected_count: int
    matched_count: int
    started_at: datetime
    closed_at: datetime | None


class InventorySessionCreate(BaseModel):
    warehouse_id: UUID
    zone_id: UUID
    started_by: UUID
    expected_count: int | None = Field(default=None, ge=0)


class AlertUpdate(BaseModel):
    status: str
    actor_user_id: UUID | None = None


class AlertOut(BaseModel):
    id: UUID
    tenant_id: UUID
    alert_type: str
    severity: str
    status: str
    warehouse_id: UUID | None
    zone_id: UUID | None
    item_id: UUID | None
    epc: str | None
    reader_id: UUID | None
    business_event_id: UUID | None
    title: str
    description: str
    evidence: dict[str, Any]
    raised_at: datetime
    acknowledged_by: UUID | None
    acknowledged_at: datetime | None
    resolved_by: UUID | None
    resolved_at: datetime | None


class AuditLogOut(BaseModel):
    id: UUID
    tenant_id: UUID
    actor_user_id: UUID | None
    action: str
    entity_type: str
    entity_id: UUID
    old_values: dict[str, Any] | None
    new_values: dict[str, Any] | None
    ip_address: str | None
    occurred_at: datetime


class ReadIn(BaseModel):
    epc: str
    reader_id: UUID
    antenna_port: int = Field(ge=1, le=32)
    rssi: int = Field(ge=-120, le=0)
    observed_at: datetime | None = None
    session_id: UUID | None = None

    @field_validator("epc")
    @classmethod
    def normalize_epc(cls, value: str) -> str:
        epc = value.strip().upper()
        if len(epc) < 16 or len(epc) > 32 or len(epc) % 2 != 0:
            raise ValueError("EPC must be 16 to 32 hex characters with even length")
        if any(char not in "0123456789ABCDEF" for char in epc):
            raise ValueError("EPC must contain only hex characters")
        return epc

    @field_validator("observed_at")
    @classmethod
    def require_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("observed_at must include a timezone")
        return value


class ReadIngestResult(BaseModel):
    raw_read_id: UUID
    item_id: UUID | None
    event_id: UUID | None
    alert_id: UUID | None
    outcome: str


@app.exception_handler(psycopg2.Error)
def handle_database_error(_request: Request, exc: psycopg2.Error) -> JSONResponse:
    primary = exc.diag.message_primary if exc.diag is not None else None
    logger.error("PostgreSQL error (pgcode=%s): %s", exc.pgcode, primary or str(exc))
    if exc.pgcode is None:
        status = 503
    elif exc.pgcode == "23505":
        status = 409
    else:
        status = 400
    return JSONResponse(
        status_code=status,
        content={"detail": primary or "Database request failed"},
    )


@app.get("/health")
def health() -> dict[str, str]:
    if not os.getenv("DATABASE_URL", "").strip():
        raise HTTPException(status_code=500, detail="DATABASE_URL is not set")
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
    finally:
        conn.close()
    return {"status": "ok", "database": "connected"}


@app.get("/tenants", response_model=list[TenantOut])
def list_tenants(conn: Conn, tenant_id: Annotated[UUID | None, Depends(optional_tenant)]) -> list[dict]:
    if tenant_id is None:
        return fetch_all(
            conn,
            """
            SELECT id, name, plan_type, status, created_at
            FROM tenants
            ORDER BY name
            """,
        )
    row = fetch_one(
        conn,
        """
        SELECT id, name, plan_type, status, created_at
        FROM tenants
        WHERE id = %s
        """,
        (tenant_id,),
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return [row]


@app.get("/warehouses", response_model=list[WarehouseOut])
def list_warehouses(conn: Conn, tenant_id: TenantId) -> list[dict]:
    return fetch_all(
        conn,
        """
        SELECT id, tenant_id, name, location, timezone
        FROM warehouses
        WHERE tenant_id = %s
        ORDER BY name
        """,
        (tenant_id,),
    )


@app.get("/zones", response_model=list[ZoneOut])
def list_zones(
    conn: Conn,
    tenant_id: TenantId,
    warehouse_id: UUID | None = None,
) -> list[dict]:
    clauses = ["tenant_id = %s"]
    params: list[Any] = [tenant_id]
    if warehouse_id is not None:
        clauses.append("warehouse_id = %s")
        params.append(warehouse_id)
    return fetch_all(
        conn,
        f"""
        SELECT id, tenant_id, warehouse_id, code, name, zone_type
        FROM zones
        WHERE {" AND ".join(clauses)}
        ORDER BY code
        """,
        tuple(params),
    )


@app.get("/products", response_model=list[ProductOut])
def list_products(
    conn: Conn,
    tenant_id: TenantId,
    category: str | None = None,
) -> list[dict]:
    clauses = ["tenant_id = %s"]
    params: list[Any] = [tenant_id]
    if category is not None:
        clauses.append("category = %s")
        params.append(category)
    return fetch_all(
        conn,
        f"""
        SELECT id, tenant_id, sku, name, category, unit_type, created_at
        FROM products
        WHERE {" AND ".join(clauses)}
        ORDER BY sku
        """,
        tuple(params),
    )


@app.get("/items", response_model=list[ItemOut])
def list_items(
    conn: Conn,
    tenant_id: TenantId,
    warehouse_id: UUID | None = None,
    status: str | None = Query(default=None, pattern="^(in_stock|in_transit|reserved|staged|exited|missing|quarantined|retired)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    clauses = ["tenant_id = %s"]
    params: list[Any] = [tenant_id]
    if warehouse_id is not None:
        clauses.append("warehouse_id = %s")
        params.append(warehouse_id)
    if status is not None:
        clauses.append("status = %s")
        params.append(status)
    params.extend([limit, offset])
    return fetch_all(
        conn,
        f"""
        SELECT id, tenant_id, product_id, warehouse_id, current_zone_id,
               parent_item_id, serial_number, packaging_level, status, last_seen_at
        FROM items
        WHERE {" AND ".join(clauses)}
        ORDER BY last_seen_at DESC NULLS LAST, serial_number
        LIMIT %s OFFSET %s
        """,
        tuple(params),
    )


@app.get("/items/{item_id}/history")
def get_item_history(
    item_id: UUID,
    conn: Conn,
    tenant_id: TenantId,
    limit: int = Query(default=50, ge=1, le=200),
) -> dict:
    item = fetch_one(
        conn,
        """
        SELECT id, tenant_id, warehouse_id, current_zone_id, status, last_seen_at
        FROM items
        WHERE id = %s AND tenant_id = %s
        """,
        (item_id, tenant_id),
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")

    reads = fetch_all(
        conn,
        """
        SELECT
            r.id,
            r.epc,
            r.reader_id,
            r.antenna_port,
            r.rssi,
            r.observed_at,
            r.session_id,
            a.zone_id,
            a.direction_role,
            z.name AS zone_name,
            z.code AS zone_code
        FROM raw_reads AS r
        JOIN rfid_tags AS t
          ON t.tenant_id = r.tenant_id
         AND t.epc = r.epc
        LEFT JOIN antennas AS a
          ON a.tenant_id = r.tenant_id
         AND a.reader_id = r.reader_id
         AND a.port_number = r.antenna_port
        LEFT JOIN zones AS z
          ON z.tenant_id = r.tenant_id
         AND z.id = a.zone_id
        WHERE r.tenant_id = %s
          AND t.item_id = %s
        ORDER BY r.observed_at DESC, r.id DESC
        LIMIT %s
        """,
        (tenant_id, item_id, limit),
    )
    return {"item_id": str(item_id), "reads": reads}

@app.get("/tags", response_model=list[TagOut])
def list_tags(
    conn: Conn,
    tenant_id: TenantId,
    epc: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    clauses = ["tenant_id = %s"]
    params: list[Any] = [tenant_id]
    if epc is not None:
        clauses.append("epc = %s")
        params.append(epc.strip().upper())
    params.extend([limit, offset])
    return fetch_all(
        conn,
        f"""
        SELECT id, tenant_id, epc, item_id, tag_status, assigned_at
        FROM rfid_tags
        WHERE {" AND ".join(clauses)}
        ORDER BY epc
        LIMIT %s OFFSET %s
        """,
        tuple(params),
    )


@app.get("/inventory/sessions", response_model=list[InventorySessionOut])
def list_inventory_sessions(
    conn: Conn,
    tenant_id: TenantId,
    warehouse_id: UUID | None = None,
    status: str | None = Query(default=None, pattern="^(open|counting|reconciling|closed|cancelled)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    clauses = ["tenant_id = %s"]
    params: list[Any] = [tenant_id]
    if warehouse_id is not None:
        clauses.append("warehouse_id = %s")
        params.append(warehouse_id)
    if status is not None:
        clauses.append("status = %s")
        params.append(status)
    params.extend([limit, offset])
    return fetch_all(
        conn,
        f"""
        SELECT id, tenant_id, warehouse_id, zone_id, started_by, status,
               expected_count, matched_count, started_at, closed_at
        FROM inventory_sessions
        WHERE {" AND ".join(clauses)}
        ORDER BY started_at DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params),
    )


@app.post("/inventory/sessions/{session_id}/close", response_model=InventorySessionOut)
def close_inventory_session(
    session_id: UUID,
    conn: Conn,
    tenant_id: TenantId,
) -> InventorySessionOut:
    existing = fetch_one(
        conn,
        """
        SELECT id, status
        FROM inventory_sessions
        WHERE tenant_id = %s AND id = %s
        """,
        (str(tenant_id), str(session_id)),
    )
    if existing is None:
        raise HTTPException(status_code=404, detail="Inventory session not found")
    row = execute_returning(
        conn,
        """
        UPDATE inventory_sessions
        SET status = 'closed',
            closed_at = COALESCE(closed_at, NOW())
        WHERE tenant_id = %s AND id = %s
        RETURNING id, tenant_id, warehouse_id, zone_id, started_by,
                  status, expected_count, matched_count, started_at, closed_at
        """,
        (str(tenant_id), str(session_id)),
    )
    write_audit(
        conn,
        tenant_id=tenant_id,
        actor_user_id=None,
        action="close_inventory_session",
        entity_type="inventory_session",
        entity_id=session_id,
        new_values={"old_status": existing["status"], "status": "closed"},
    )
    return InventorySessionOut(**row)


@app.post("/inventory/sessions", response_model=InventorySessionOut, status_code=201)
def open_inventory_session(
    body: InventorySessionCreate,
    conn: Conn,
    tenant_id: TenantId,
) -> dict:
    warehouse = fetch_one(
        conn,
        "SELECT id FROM warehouses WHERE id = %s AND tenant_id = %s",
        (body.warehouse_id, tenant_id),
    )
    if warehouse is None:
        raise HTTPException(status_code=404, detail="Warehouse not found")
    zone = fetch_one(
        conn,
        "SELECT id, warehouse_id FROM zones WHERE id = %s AND tenant_id = %s",
        (body.zone_id, tenant_id),
    )
    if zone is None:
        raise HTTPException(status_code=404, detail="Zone not found")
    if zone["warehouse_id"] != body.warehouse_id:
        raise HTTPException(status_code=400, detail="Zone does not belong to the warehouse")
    user = fetch_one(
        conn,
        "SELECT id FROM users WHERE id = %s AND tenant_id = %s",
        (body.started_by, tenant_id),
    )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    if body.expected_count is None:
        counted = fetch_one(
            conn,
            """
            SELECT count(*) AS expected_count
            FROM items
            WHERE tenant_id = %s
              AND warehouse_id = %s
              AND current_zone_id = %s
              AND status NOT IN ('exited', 'retired')
            """,
            (tenant_id, body.warehouse_id, body.zone_id),
        )
        expected_count = int(counted["expected_count"]) if counted else 0
    else:
        expected_count = body.expected_count

    session = execute_returning(
        conn,
        """
        INSERT INTO inventory_sessions (
            tenant_id, warehouse_id, zone_id, started_by, status,
            expected_count, matched_count
        )
        VALUES (%s, %s, %s, %s, 'open', %s, 0)
        RETURNING id, tenant_id, warehouse_id, zone_id, started_by, status,
                  expected_count, matched_count, started_at, closed_at
        """,
        (tenant_id, body.warehouse_id, body.zone_id, body.started_by, expected_count),
    )
    write_audit(
        conn,
        tenant_id=tenant_id,
        actor_user_id=body.started_by,
        action="open_inventory_session",
        entity_type="inventory_session",
        entity_id=session["id"],
        new_values=session,
    )
    return session


@app.get("/alerts", response_model=list[AlertOut])
def list_alerts(
    conn: Conn,
    tenant_id: TenantId,
    status: str | None = Query(default=None, pattern="^(open|acknowledged|resolved)$"),
    alert_type: str | None = Query(
        default=None,
        pattern="^(unauthorized_exit|missing_item|unknown_epc|reader_offline|zone_mismatch)$",
    ),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    clauses = ["tenant_id = %s"]
    params: list[Any] = [tenant_id]
    if status is not None:
        clauses.append("status = %s")
        params.append(status)
    if alert_type is not None:
        clauses.append("alert_type = %s")
        params.append(alert_type)
    params.extend([limit, offset])
    rows = fetch_all(
        conn,
        f"""
        SELECT id, tenant_id, alert_type, severity, status, warehouse_id, zone_id,
               item_id, epc, reader_id, business_event_id, title, description,
               evidence, raised_at, acknowledged_by, acknowledged_at, resolved_by, resolved_at
        FROM alerts
        WHERE {" AND ".join(clauses)}
        ORDER BY raised_at DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params),
    )
    return [normalize_json(row, "evidence") for row in rows]


@app.patch("/alerts/{alert_id}", response_model=AlertOut)
def update_alert(
    alert_id: UUID,
    body: AlertUpdate,
    conn: Conn,
    tenant_id: TenantId,
) -> AlertOut:
    if body.status not in {"open", "acknowledged", "resolved"}:
        raise HTTPException(status_code=400, detail="Invalid alert status")
    existing = fetch_one(
        conn,
        """
        SELECT id, status, acknowledged_by, acknowledged_at, resolved_by, resolved_at
        FROM alerts
        WHERE tenant_id = %s AND id = %s
        """,
        (str(tenant_id), str(alert_id)),
    )
    if existing is None:
        raise HTTPException(status_code=404, detail="Alert not found")

    if body.status in {"acknowledged", "resolved"} and body.actor_user_id is None and existing["acknowledged_by"] is None:
        raise HTTPException(
            status_code=400,
            detail="actor_user_id is required when acknowledging or resolving an alert",
        )

    actor_str = str(body.actor_user_id) if body.actor_user_id else None
    row = execute_returning(
        conn,
        """
        UPDATE alerts
        SET status = %s,
            acknowledged_by = CASE
                WHEN %s = 'open' THEN NULL
                WHEN %s IN ('acknowledged', 'resolved') THEN COALESCE(acknowledged_by, %s)
                ELSE acknowledged_by
            END,
            acknowledged_at = CASE
                WHEN %s = 'open' THEN NULL
                WHEN %s IN ('acknowledged', 'resolved') THEN COALESCE(acknowledged_at, NOW())
                ELSE acknowledged_at
            END,
            resolved_by = CASE
                WHEN %s = 'resolved' THEN COALESCE(resolved_by, %s)
                ELSE NULL
            END,
            resolved_at = CASE
                WHEN %s = 'resolved' THEN COALESCE(resolved_at, NOW())
                ELSE NULL
            END
        WHERE tenant_id = %s AND id = %s
        RETURNING id, tenant_id, alert_type, severity, status, warehouse_id, zone_id,
                  item_id, epc, reader_id, business_event_id, title, description,
                  evidence, raised_at, acknowledged_by, acknowledged_at,
                  resolved_by, resolved_at
        """,
        (
            body.status,
            body.status,
            body.status, actor_str,
            body.status,
            body.status,
            body.status, actor_str,
            body.status,
            str(tenant_id), str(alert_id),
        ),
    )
    write_audit(
        conn,
        tenant_id=tenant_id,
        actor_user_id=body.actor_user_id,
        action="update_alert",
        entity_type="alert",
        entity_id=alert_id,
        new_values={"old_status": existing["status"], "status": body.status},
    )
    return AlertOut(**row)


@app.get("/audit-logs", response_model=list[AuditLogOut])
def list_audit_logs(
    conn: Conn,
    tenant_id: TenantId,
    entity_type: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    clauses = ["tenant_id = %s"]
    params: list[Any] = [tenant_id]
    if entity_type is not None:
        clauses.append("entity_type = %s")
        params.append(entity_type)
    params.extend([limit, offset])
    rows = fetch_all(
        conn,
        f"""
        SELECT id, tenant_id, actor_user_id, action, entity_type, entity_id,
               old_values, new_values, ip_address::text AS ip_address, occurred_at
        FROM audit_logs
        WHERE {" AND ".join(clauses)}
        ORDER BY occurred_at DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params),
    )
    return [normalize_json(normalize_json(row, "old_values"), "new_values") for row in rows]


@app.post("/reads", response_model=ReadIngestResult, status_code=201)
def ingest_read(body: ReadIn, conn: Conn, tenant_id: TenantId) -> ReadIngestResult:
    observed_at = body.observed_at or datetime.now(timezone.utc)
    reader = fetch_one(
        conn,
        """
        SELECT id, warehouse_id
        FROM readers
        WHERE id = %s AND tenant_id = %s
        """,
        (body.reader_id, tenant_id),
    )
    if reader is None:
        raise HTTPException(status_code=404, detail="Reader not found")
    if body.session_id is not None:
        session = fetch_one(
            conn,
            "SELECT id FROM inventory_sessions WHERE id = %s AND tenant_id = %s",
            (body.session_id, tenant_id),
        )
        if session is None:
            raise HTTPException(status_code=404, detail="Inventory session not found")

    antenna = fetch_one(
        conn,
        """
        SELECT a.zone_id, a.direction_role, z.warehouse_id, z.zone_type, z.name AS zone_name
        FROM antennas AS a
        JOIN zones AS z
          ON z.id = a.zone_id
         AND z.tenant_id = a.tenant_id
        WHERE a.tenant_id = %s
          AND a.reader_id = %s
          AND a.port_number = %s
        """,
        (tenant_id, body.reader_id, body.antenna_port),
    )
    tag = fetch_one(
        conn,
        """
        SELECT id, item_id
        FROM rfid_tags
        WHERE tenant_id = %s AND epc = %s
        """,
        (tenant_id, body.epc),
    )
    raw = execute_returning(
        conn,
        """
        INSERT INTO raw_reads (
            tenant_id, epc, reader_id, antenna_port, rssi, observed_at, session_id
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            tenant_id,
            body.epc,
            body.reader_id,
            body.antenna_port,
            body.rssi,
            observed_at,
            body.session_id,
        ),
    )

    item = None
    if tag is not None and tag["item_id"] is not None:
        item = fetch_one(
            conn,
            """
            SELECT id, warehouse_id, current_zone_id, status, last_seen_at
            FROM items
            WHERE id = %s AND tenant_id = %s
            FOR UPDATE
            """,
            (tag["item_id"], tenant_id),
        )

    event_id: UUID | None = None
    alert_id: UUID | None = None
    if item is None:
        outcome = "unknown_epc"
        alert_id = ensure_alert(
            conn,
            tenant_id=tenant_id,
            alert_type="unknown_epc",
            severity="medium",
            warehouse_id=reader["warehouse_id"],
            zone_id=antenna["zone_id"] if antenna else None,
            item_id=None,
            epc=body.epc,
            reader_id=body.reader_id,
            business_event_id=None,
            title="Unknown EPC",
            description=f"EPC {body.epc} is not assigned to an item in this tenant.",
            evidence=evidence_for(body, observed_at, raw["id"], antenna, None),
        )
    else:
        late = item["last_seen_at"] is not None and observed_at < item["last_seen_at"]
        if late:
            outcome = "late_read"
            event_id = write_event(
                conn,
                tenant_id=tenant_id,
                event_type="movement",
                item=item,
                body=body,
                reader=reader,
                antenna=antenna,
                raw_read_id=raw["id"],
                observed_at=observed_at,
                outcome=outcome,
                to_zone_id=item["current_zone_id"],
                exit_order_id=None,
            )
        else:
            outcome, event_id, alert_id = apply_current_sighting(
                conn,
                tenant_id=tenant_id,
                item=item,
                body=body,
                reader=reader,
                antenna=antenna,
                raw_read_id=raw["id"],
                observed_at=observed_at,
            )

    write_audit(
        conn,
        tenant_id=tenant_id,
        actor_user_id=None,
        action="ingest_read",
        entity_type="raw_read",
        entity_id=raw["id"],
        new_values={
            "epc": body.epc,
            "reader_id": body.reader_id,
            "antenna_port": body.antenna_port,
            "rssi": body.rssi,
            "outcome": outcome,
            "item_id": item["id"] if item else None,
            "event_id": event_id,
            "alert_id": alert_id,
        },
    )
    if body.session_id is not None:
        matched_item_id = str(item["id"]) if item is not None else None
        result_status = "matched" if matched_item_id is not None else "unexpected"
        fetch_one(
            conn,
            """
            INSERT INTO inventory_session_items (
                tenant_id, session_id, item_id, epc, result_status
            )
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, session_id, epc) DO NOTHING
            RETURNING id
            """,
            (tenant_id, str(body.session_id), matched_item_id, body.epc, result_status),
        )
        conn.cursor().execute(
            """
            UPDATE inventory_sessions
            SET matched_count = (
                SELECT COUNT(*)
                FROM inventory_session_items
                WHERE tenant_id = %s
                  AND session_id = %s
                  AND result_status = 'matched'
            )
            WHERE tenant_id = %s AND id = %s
            """,
            (tenant_id, str(body.session_id), tenant_id, str(body.session_id)),
        )
    return ReadIngestResult(
        raw_read_id=raw["id"],
        item_id=item["id"] if item else None,
        event_id=event_id,
        alert_id=alert_id,
        outcome=outcome,
    )


def apply_current_sighting(
    conn: PgConnection,
    *,
    tenant_id: UUID,
    item: dict[str, Any],
    body: ReadIn,
    reader: dict[str, Any],
    antenna: dict[str, Any] | None,
    raw_read_id: UUID,
    observed_at: datetime,
) -> tuple[str, UUID, UUID | None]:
    same_warehouse = antenna is not None and antenna["warehouse_id"] == item["warehouse_id"]
    observed_zone_id = antenna["zone_id"] if same_warehouse else item["current_zone_id"]
    direction = antenna["direction_role"] if antenna else None
    zone_type = antenna["zone_type"] if antenna else None
    leaving = same_warehouse and (
        direction == "exit" or (zone_type == "exit" and direction == "bidirectional")
    )

    if antenna is not None and not same_warehouse:
        update_item(conn, tenant_id, item["id"], observed_at, item["current_zone_id"], item["status"])
        event_id = write_event(
            conn,
            tenant_id=tenant_id,
            event_type="movement",
            item=item,
            body=body,
            reader=reader,
            antenna=antenna,
            raw_read_id=raw_read_id,
            observed_at=observed_at,
            outcome="zone_mismatch",
            to_zone_id=antenna["zone_id"],
            exit_order_id=None,
        )
        alert_id = ensure_alert(
            conn,
            tenant_id=tenant_id,
            alert_type="zone_mismatch",
            severity="high",
            warehouse_id=reader["warehouse_id"],
            zone_id=antenna["zone_id"],
            item_id=item["id"],
            epc=body.epc,
            reader_id=body.reader_id,
            business_event_id=event_id,
            title="Item seen outside its warehouse",
            description=f"EPC {body.epc} was read in a warehouse that does not hold the item.",
            evidence=evidence_for(body, observed_at, raw_read_id, antenna, None),
        )
        return "zone_mismatch", event_id, alert_id

    if leaving and item["status"] != "exited":
        order_line = fetch_one(
            conn,
            """
            SELECT eoi.id, eoi.exit_order_id
            FROM exit_order_items AS eoi
            JOIN exit_orders AS eo
              ON eo.id = eoi.exit_order_id
             AND eo.tenant_id = eoi.tenant_id
            WHERE eoi.tenant_id = %s
              AND eoi.item_id = %s
              AND eoi.crossed_at IS NULL
              AND eo.warehouse_id = %s
              AND eo.status IN ('approved', 'in_progress')
              AND eo.valid_from <= %s
              AND eo.valid_until >= %s
            ORDER BY eo.valid_until
            LIMIT 1
            FOR UPDATE OF eoi, eo
            """,
            (tenant_id, item["id"], reader["warehouse_id"], observed_at, observed_at),
        )
        if order_line is not None:
            execute(
                conn,
                """
                UPDATE exit_order_items
                SET crossed_at = %s
                WHERE id = %s AND tenant_id = %s
                """,
                (observed_at, order_line["id"], tenant_id),
            )
            execute(
                conn,
                """
                UPDATE exit_orders
                SET status = CASE
                    WHEN NOT EXISTS (
                        SELECT 1
                        FROM exit_order_items
                        WHERE tenant_id = %s
                          AND exit_order_id = %s
                          AND crossed_at IS NULL
                    ) THEN 'completed'
                    ELSE 'in_progress'
                END
                WHERE id = %s
                  AND tenant_id = %s
                  AND status IN ('approved', 'in_progress')
                """,
                (tenant_id, order_line["exit_order_id"], order_line["exit_order_id"], tenant_id),
            )
            update_item(conn, tenant_id, item["id"], observed_at, observed_zone_id, "exited")
            event_id = write_event(
                conn,
                tenant_id=tenant_id,
                event_type="authorized_exit",
                item=item,
                body=body,
                reader=reader,
                antenna=antenna,
                raw_read_id=raw_read_id,
                observed_at=observed_at,
                outcome="authorized_exit",
                to_zone_id=observed_zone_id,
                exit_order_id=order_line["exit_order_id"],
            )
            return "authorized_exit", event_id, None

        next_status = "in_transit" if item["status"] in MOVABLE_STATUSES else item["status"]
        update_item(conn, tenant_id, item["id"], observed_at, observed_zone_id, next_status)
        event_id = write_event(
            conn,
            tenant_id=tenant_id,
            event_type="unauthorized_exit",
            item=item,
            body=body,
            reader=reader,
            antenna=antenna,
            raw_read_id=raw_read_id,
            observed_at=observed_at,
            outcome="unauthorized_exit",
            to_zone_id=observed_zone_id,
            exit_order_id=None,
        )
        alert_id = ensure_alert(
            conn,
            tenant_id=tenant_id,
            alert_type="unauthorized_exit",
            severity="critical",
            warehouse_id=reader["warehouse_id"],
            zone_id=observed_zone_id,
            item_id=item["id"],
            epc=body.epc,
            reader_id=body.reader_id,
            business_event_id=event_id,
            title="Unauthorized exit",
            description=f"EPC {body.epc} was read at the exit without an approved exit order.",
            evidence=evidence_for(body, observed_at, raw_read_id, antenna, None),
        )
        return "unauthorized_exit", event_id, alert_id

    zone_changed = (
        same_warehouse
        and antenna is not None
        and observed_zone_id != item["current_zone_id"]
    )
    if zone_changed:
        update_item(conn, tenant_id, item["id"], observed_at, observed_zone_id, item["status"])
        event_id = write_event(
            conn,
            tenant_id=tenant_id,
            event_type="zone_entry",
            item=item,
            body=body,
            reader=reader,
            antenna=antenna,
            raw_read_id=raw_read_id,
            observed_at=observed_at,
            outcome="zone_entry",
            to_zone_id=observed_zone_id,
            exit_order_id=None,
        )
        alert_id = None
        if item["status"] == "exited":
            alert_id = ensure_alert(
                conn,
                tenant_id=tenant_id,
                alert_type="zone_mismatch",
                severity="high",
                warehouse_id=reader["warehouse_id"],
                zone_id=observed_zone_id,
                item_id=item["id"],
                epc=body.epc,
                reader_id=body.reader_id,
                business_event_id=event_id,
                title="Exited item seen inside the warehouse",
                description=f"EPC {body.epc} was marked exited and then read in {antenna['zone_name']}.",
                evidence=evidence_for(body, observed_at, raw_read_id, antenna, None),
            )
        return "zone_entry", event_id, alert_id

    update_item(conn, tenant_id, item["id"], observed_at, item["current_zone_id"], item["status"])
    event_id = write_event(
        conn,
        tenant_id=tenant_id,
        event_type="movement",
        item=item,
        body=body,
        reader=reader,
        antenna=antenna,
        raw_read_id=raw_read_id,
        observed_at=observed_at,
        outcome="movement",
        to_zone_id=item["current_zone_id"],
        exit_order_id=None,
    )
    return "movement", event_id, None


def update_item(
    conn: PgConnection,
    tenant_id: UUID,
    item_id: UUID,
    last_seen_at: datetime,
    zone_id: UUID | None,
    status: str,
) -> None:
    if status not in ITEM_STATUSES:
        raise HTTPException(status_code=400, detail="Unsupported item status")
    execute(
        conn,
        """
        UPDATE items
        SET last_seen_at = %s,
            current_zone_id = %s,
            status = %s
        WHERE id = %s AND tenant_id = %s
        """,
        (last_seen_at, zone_id, status, item_id, tenant_id),
    )


def write_event(
    conn: PgConnection,
    *,
    tenant_id: UUID,
    event_type: str,
    item: dict[str, Any],
    body: ReadIn,
    reader: dict[str, Any],
    antenna: dict[str, Any] | None,
    raw_read_id: UUID,
    observed_at: datetime,
    outcome: str,
    to_zone_id: UUID | None,
    exit_order_id: UUID | None,
) -> UUID:
    row = execute_returning(
        conn,
        """
        INSERT INTO business_events (
            tenant_id, event_type, item_id, epc, warehouse_id, from_zone_id, to_zone_id,
            reader_id, exit_order_id, inventory_session_id, raw_read_id, details, occurred_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            tenant_id,
            event_type,
            item["id"],
            body.epc,
            reader["warehouse_id"],
            item["current_zone_id"],
            to_zone_id,
            body.reader_id,
            exit_order_id,
            body.session_id,
            raw_read_id,
            Json(
                {
                    "rssi": body.rssi,
                    "antenna_port": body.antenna_port,
                    "outcome": outcome,
                    "zone_type": antenna["zone_type"] if antenna else None,
                    "direction_role": antenna["direction_role"] if antenna else None,
                }
            ),
            observed_at,
        ),
    )
    return row["id"]


def ensure_alert(conn: PgConnection, **kwargs: Any) -> UUID:
    existing = fetch_one(
        conn,
        """
        SELECT id
        FROM alerts
        WHERE tenant_id = %s
          AND alert_type = %s
          AND epc = %s
          AND status = 'open'
        ORDER BY raised_at DESC
        LIMIT 1
        """,
        (kwargs["tenant_id"], kwargs["alert_type"], kwargs["epc"]),
    )
    if existing is not None:
        return existing["id"]
    row = execute_returning(
        conn,
        """
        INSERT INTO alerts (
            tenant_id, alert_type, severity, status, warehouse_id, zone_id, item_id,
            epc, reader_id, business_event_id, title, description, evidence
        )
        VALUES (%s, %s, %s, 'open', %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            kwargs["tenant_id"],
            kwargs["alert_type"],
            kwargs["severity"],
            kwargs["warehouse_id"],
            kwargs["zone_id"],
            kwargs["item_id"],
            kwargs["epc"],
            kwargs["reader_id"],
            kwargs["business_event_id"],
            kwargs["title"],
            kwargs["description"],
            Json(jsonable(kwargs["evidence"])),
        ),
    )
    return row["id"]


def evidence_for(
    body: ReadIn,
    observed_at: datetime,
    raw_read_id: UUID,
    antenna: dict[str, Any] | None,
    exit_order_id: UUID | None,
) -> dict[str, Any]:
    return {
        "reader_id": str(body.reader_id),
        "antenna_port": body.antenna_port,
        "rssi": body.rssi,
        "epc": body.epc,
        "observed_at": observed_at.isoformat(),
        "zone_id": str(antenna["zone_id"]) if antenna else None,
        "exit_order_id": str(exit_order_id) if exit_order_id else None,
        "raw_read_ids": [str(raw_read_id)],
    }


def write_audit(
    conn: PgConnection,
    *,
    tenant_id: UUID,
    actor_user_id: UUID | None,
    action: str,
    entity_type: str,
    entity_id: UUID,
    new_values: dict[str, Any],
) -> None:
    execute(
        conn,
        """
        INSERT INTO audit_logs (
            tenant_id, actor_user_id, action, entity_type, entity_id, new_values
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (tenant_id, actor_user_id, action, entity_type, entity_id, Json(jsonable(new_values))),
    )



@app.get("/readiness")
def readiness(conn: Conn) -> dict[str, Any]:
    tenant_row = fetch_one(conn, "SELECT COUNT(*)::int AS cnt FROM tenants")
    api_key_enabled = bool(os.getenv("NEXUS_API_KEY", "").strip())
    cors_raw = os.getenv("CORS_ORIGINS", "*").strip()
    return {
        "status": "ready",
        "version": app.version,
        "database": "connected",
        "tenants_count": tenant_row["cnt"] if tenant_row else 0,
        "security": {
            "api_key_enabled": api_key_enabled,
            "cors_mode": "wildcard" if cors_raw in ("", "*") else "restricted",
        },
    }


def normalize_json(row: dict[str, Any], key: str) -> dict[str, Any]:
    value = row.get(key)
    if isinstance(value, str):
        row[key] = json.loads(value)
    return row

# ==============================================================================
# ENTERPRISE RFID INTELLIGENCE EXTENSIONS (EPCIS, ANALYTICS, REAL-TIME SSE, DB INDEXES)
# ==============================================================================
import asyncio
import json as _json
from fastapi.responses import StreamingResponse


def classify_epc_standard(epc: str) -> dict:
    clean = (epc or "").strip().upper()
    if clean.startswith("3034") or clean.startswith("3035") or "SGTIN" in clean:
        standard = "GS1 SGTIN-96"
    elif clean.startswith("3114") or "SSCC" in clean:
        standard = "GS1 SSCC-96"
    elif clean.startswith("3414") or "GIAI" in clean:
        standard = "GS1 GIAI-96"
    elif len(clean) == 24 and all(c in "0123456789ABCDEF" for c in clean):
        standard = "EPC Gen2 96-bit Hex"
    else:
        standard = "Enterprise Custom EPC"
    return {"epc": clean, "gs1_standard": standard, "bit_length": len(clean) * 4}


def classify_rssi_quality(rssi: int | float | None) -> str:
    if rssi is None:
        return "Unknown"
    if rssi >= -52:
        return "Excellent"
    if rssi >= -67:
        return "Good"
    return "Weak"


def ensure_enterprise_indexes(conn) -> list[str]:
    applied = []
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'audit_logs'
            """
        )
        audit_cols = {r[0] for r in cur.fetchall()}
        time_col = next(
            (c for c in ("created_at", "occurred_at", "logged_at", "timestamp", "recorded_at", "ts", "updated_at") if c in audit_cols),
            None,
        )

        statements = [
            ("idx_raw_reads_tenant_epc_obs", "CREATE INDEX IF NOT EXISTS idx_raw_reads_tenant_epc_obs ON raw_reads (tenant_id, epc, observed_at DESC)"),
            ("idx_alerts_tenant_status_raised", "CREATE INDEX IF NOT EXISTS idx_alerts_tenant_status_raised ON alerts (tenant_id, status, raised_at DESC)"),
            ("idx_items_tenant_zone_status", "CREATE INDEX IF NOT EXISTS idx_items_tenant_zone_status ON items (tenant_id, current_zone_id, status)"),
        ]
        if time_col:
            statements.append(
                ("idx_audit_logs_tenant_time", f"CREATE INDEX IF NOT EXISTS idx_audit_logs_tenant_time ON audit_logs (tenant_id, {time_col} DESC)")
            )
        elif "tenant_id" in audit_cols:
            statements.append(
                ("idx_audit_logs_tenant", "CREATE INDEX IF NOT EXISTS idx_audit_logs_tenant ON audit_logs (tenant_id)")
            )

        for idx_name, stmt in statements:
            cur.execute(stmt)
            applied.append(idx_name)
    conn.commit()
    return applied


@app.get("/analytics/overview")
def get_analytics_overview(conn: Conn, tenant_id: TenantId) -> dict:
    indexes_ready = ensure_enterprise_indexes(conn)

    item_stats = fetch_one(
        conn,
        """
        SELECT
            COUNT(*) AS total_items,
            COUNT(*) FILTER (WHERE status = 'in_stock') AS in_stock_items,
            COUNT(*) FILTER (WHERE status = 'missing') AS missing_items,
            COUNT(*) FILTER (WHERE status = 'in_transit') AS in_transit_items
        FROM items
        WHERE tenant_id = %s
        """,
        (tenant_id,),
    ) or {"total_items": 0, "in_stock_items": 0, "missing_items": 0, "in_transit_items": 0}

    total_items = int(item_stats["total_items"] or 0)
    missing_items = int(item_stats["missing_items"] or 0)
    stock_accuracy = round(((total_items - missing_items) / total_items) * 100, 2) if total_items > 0 else 100.0

    alert_stats = fetch_one(
        conn,
        """
        SELECT
            COUNT(*) AS total_alerts,
            COUNT(*) FILTER (WHERE status = 'open') AS open_alerts,
            COUNT(*) FILTER (WHERE status = 'acknowledged') AS acknowledged_alerts,
            COUNT(*) FILTER (WHERE status = 'resolved') AS resolved_alerts,
            ROUND(AVG(EXTRACT(EPOCH FROM (resolved_at - raised_at)) / 60.0)
                  FILTER (WHERE resolved_at IS NOT NULL AND raised_at IS NOT NULL)::numeric, 2) AS mttr_minutes
        FROM alerts
        WHERE tenant_id = %s
        """,
        (tenant_id,),
    ) or {"total_alerts": 0, "open_alerts": 0, "acknowledged_alerts": 0, "resolved_alerts": 0, "mttr_minutes": None}

    read_stats = fetch_one(
        conn,
        """
        SELECT
            COUNT(*) AS total_reads,
            COUNT(*) FILTER (WHERE observed_at >= NOW() - INTERVAL '24 hours') AS reads_last_24h,
            ROUND(AVG(rssi)::numeric, 1) AS avg_rssi
        FROM raw_reads
        WHERE tenant_id = %s
        """,
        (tenant_id,),
    ) or {"total_reads": 0, "reads_last_24h": 0, "avg_rssi": None}

    zone_occupancy = fetch_all(
        conn,
        """
        SELECT
            z.id AS zone_id,
            z.name AS zone_name,
            z.code AS zone_code,
            z.zone_type,
            COUNT(i.id) AS item_count
        FROM zones AS z
        LEFT JOIN items AS i
          ON i.tenant_id = z.tenant_id
         AND i.current_zone_id = z.id
        WHERE z.tenant_id = %s
        GROUP BY z.id, z.name, z.code, z.zone_type
        ORDER BY item_count DESC, z.name ASC
        """,
        (tenant_id,),
    )

    recent_reads = fetch_all(
        conn,
        """
        SELECT epc, rssi, observed_at, reader_id, antenna_port
        FROM raw_reads
        WHERE tenant_id = %s
        ORDER BY observed_at DESC
        LIMIT 10
        """,
        (tenant_id,),
    )

    epcis_feed = []
    for rd in recent_reads:
        epc_meta = classify_epc_standard(rd["epc"])
        epcis_feed.append({
            "epcis_type": "ObjectEvent",
            "action": "OBSERVE",
            "epc": epc_meta["epc"],
            "gs1_standard": epc_meta["gs1_standard"],
            "rssi": rd["rssi"],
            "signal_quality": classify_rssi_quality(rd["rssi"]),
            "reader_id": str(rd["reader_id"]),
            "antenna_port": rd["antenna_port"],
            "observed_at": rd["observed_at"].isoformat() if rd["observed_at"] else None,
        })

    return {
        "kpis": {
            "stock_accuracy_pct": stock_accuracy,
            "total_items": total_items,
            "in_stock_items": int(item_stats["in_stock_items"] or 0),
            "missing_items": missing_items,
            "in_transit_items": int(item_stats["in_transit_items"] or 0),
            "total_alerts": int(alert_stats["total_alerts"] or 0),
            "open_alerts": int(alert_stats["open_alerts"] or 0),
            "acknowledged_alerts": int(alert_stats["acknowledged_alerts"] or 0),
            "resolved_alerts": int(alert_stats["resolved_alerts"] or 0),
            "mttr_minutes": float(alert_stats["mttr_minutes"]) if alert_stats["mttr_minutes"] is not None else 0.0,
            "total_reads": int(read_stats["total_reads"] or 0),
            "reads_last_24h": int(read_stats["reads_last_24h"] or 0),
            "avg_rssi_dbm": float(read_stats["avg_rssi"]) if read_stats["avg_rssi"] is not None else None,
        },
        "zone_occupancy": zone_occupancy,
        "epcis_telemetry_sample": epcis_feed,
        "db_indexes": indexes_ready,
    }


@app.get("/stream/events")
async def stream_realtime_events(tenant_id: TenantId, max_ticks: int = Query(default=0, ge=0, le=10)):
    async def event_generator():
        ticks = 0
        while True:
            gen = get_conn()
            conn = next(gen)
            try:
                latest_read = fetch_one(
                    conn,
                    """
                    SELECT id, epc, rssi, observed_at, reader_id, antenna_port
                    FROM raw_reads
                    WHERE tenant_id = %s
                    ORDER BY observed_at DESC
                    LIMIT 1
                    """,
                    (tenant_id,),
                )
                open_alerts = fetch_one(
                    conn,
                    """
                    SELECT COUNT(*) AS cnt
                    FROM alerts
                    WHERE tenant_id = %s AND status = 'open'
                    """,
                    (tenant_id,),
                )
            finally:
                gen.close()

            payload = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "open_alerts": int((open_alerts or {}).get("cnt", 0)),
                "latest_read": {
                    "id": str(latest_read["id"]),
                    "epc": latest_read["epc"],
                    "gs1_standard": classify_epc_standard(latest_read["epc"])["gs1_standard"],
                    "rssi": latest_read["rssi"],
                    "signal_quality": classify_rssi_quality(latest_read["rssi"]),
                    "observed_at": latest_read["observed_at"].isoformat() if latest_read["observed_at"] else None,
                } if latest_read else None,
            }
            yield f"event: telemetry\ndata: {_json.dumps(payload)}\n\n"
            ticks += 1
            if max_ticks and ticks >= max_ticks:
                break
            await asyncio.sleep(3)

    return StreamingResponse(event_generator(), media_type="text/event-stream")

# ==============================================================================
# SMART RULES ENGINE & EXECUTIVE REPORT EXPORT
# ==============================================================================
import csv as _csv
import io as _io
from fastapi.responses import Response


@app.get("/rules/evaluate")
def evaluate_smart_rules(conn: Conn, tenant_id: TenantId) -> dict:
    weak_reads = fetch_all(
        conn,
        """
        SELECT id, epc, reader_id, antenna_port, rssi, observed_at
        FROM raw_reads
        WHERE tenant_id = %s AND rssi IS NOT NULL AND rssi < -67
        ORDER BY observed_at DESC
        LIMIT 20
        """,
        (tenant_id,),
    )

    open_alerts = fetch_all(
        conn,
        """
        SELECT id, title, status, raised_at
        FROM alerts
        WHERE tenant_id = %s AND status = 'open'
        ORDER BY raised_at DESC
        LIMIT 20
        """,
        (tenant_id,),
    )

    missing_items = fetch_all(
        conn,
        """
        SELECT id, status, current_zone_id, last_seen_at
        FROM items
        WHERE tenant_id = %s AND status = 'missing'
        ORDER BY last_seen_at DESC NULLS LAST
        LIMIT 20
        """,
        (tenant_id,),
    )

    findings = []
    for wr in weak_reads:
        findings.append({
            "rule_code": "RF_WEAK_SIGNAL",
            "severity": "Warning",
            "title": f"Weak RF signal ({wr['rssi']} dBm) on EPC {wr['epc']}",
            "entity_type": "raw_read",
            "entity_id": str(wr["id"]),
            "observed_at": wr["observed_at"].isoformat() if wr["observed_at"] else None,
        })

    for al in open_alerts:
        findings.append({
            "rule_code": "OPEN_EXCEPTION_SLA",
            "severity": "Critical",
            "title": al.get("title") or "Open exception alert",
            "entity_type": "alert",
            "entity_id": str(al["id"]),
            "observed_at": al["raised_at"].isoformat() if al.get("raised_at") else None,
        })

    for mi in missing_items:
        findings.append({
            "rule_code": "MISSING_ASSET_RISK",
            "severity": "Critical",
            "title": f"Missing asset: {mi.get('id')}",
            "entity_type": "item",
            "entity_id": str(mi["id"]),
            "observed_at": mi["last_seen_at"].isoformat() if mi.get("last_seen_at") else None,
        })

    return {
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "total_findings": len(findings),
        "summary": {
            "weak_rf_reads": len(weak_reads),
            "open_alerts": len(open_alerts),
            "missing_items": len(missing_items),
        },
        "findings": findings,
    }


@app.get("/analytics/export")
def export_analytics_report(
    conn: Conn,
    tenant_id: TenantId,
    fmt: str = Query(default="csv", pattern="^(csv|json)$"),
    x_user_role: str | None = Header(default="admin", alias="X-User-Role"),
):
    role = (x_user_role or "viewer").strip().lower()
    if role not in {"admin", "operator", "auditor"}:
        raise HTTPException(status_code=403, detail=f"Role '{role}' is not permitted to export analytics")
    overview = get_analytics_overview(conn=conn, tenant_id=tenant_id)
    if fmt == "json":
        return Response(
            content=_json.dumps(overview, indent=2, default=str),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="nexus-rfid-executive-report.json"'},
        )

    buf = _io.StringIO()
    writer = _csv.writer(buf)
    writer.writerow(["Section", "Metric / Zone", "Value / Count", "Extra"])
    for k, v in overview["kpis"].items():
        writer.writerow(["KPI", k, v, ""])
    for z in overview["zone_occupancy"]:
        writer.writerow(["Zone Occupancy", z["zone_name"], z["item_count"], z.get("zone_code") or ""])

    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="nexus-rfid-executive-report.csv"'},
    )
