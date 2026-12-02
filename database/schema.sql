-- NEXUS RFID INTELLIGENCE
-- PostgreSQL 14+
--
-- Multi-tenant isolation: every operational row carries tenant_id.
-- Cross-table references use composite foreign keys (tenant_id, id) so a
-- row can only point at rows that belong to the same tenant.
-- audit_logs rejects UPDATE and DELETE.

BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ---------------------------------------------------------------------------
-- tenants
-- ---------------------------------------------------------------------------

CREATE TABLE tenants (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name TEXT NOT NULL,
  plan_type TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT ck_tenants_name CHECK (char_length(btrim(name)) > 0),
  CONSTRAINT ck_tenants_plan_type CHECK (plan_type IN ('trial', 'standard', 'professional', 'enterprise')),
  CONSTRAINT ck_tenants_status CHECK (status IN ('active', 'suspended', 'closed'))
);

-- ---------------------------------------------------------------------------
-- users
-- ---------------------------------------------------------------------------

CREATE TABLE users (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  full_name TEXT NOT NULL,
  email TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL,
  badge_rfid_epc TEXT,
  is_active BOOLEAN NOT NULL DEFAULT true,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_users_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT uq_users_tenant_email UNIQUE (tenant_id, email),
  CONSTRAINT fk_users_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT ck_users_full_name CHECK (char_length(btrim(full_name)) > 0),
  CONSTRAINT ck_users_email CHECK (
    email = lower(email)
    AND email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'
  ),
  CONSTRAINT ck_users_password_hash CHECK (char_length(password_hash) > 0),
  CONSTRAINT ck_users_role CHECK (role IN (
    'tenant_admin', 'warehouse_manager', 'operator', 'auditor', 'viewer'
  )),
  CONSTRAINT ck_users_badge_epc CHECK (
    badge_rfid_epc IS NULL
    OR (
      badge_rfid_epc ~ '^[0-9A-F]{16,32}$'
      AND length(badge_rfid_epc) % 2 = 0
    )
  )
);

CREATE UNIQUE INDEX uq_users_tenant_badge
  ON users (tenant_id, badge_rfid_epc)
  WHERE badge_rfid_epc IS NOT NULL;

CREATE INDEX idx_users_tenant_role
  ON users (tenant_id, role)
  WHERE is_active;

-- ---------------------------------------------------------------------------
-- warehouses
-- ---------------------------------------------------------------------------

CREATE TABLE warehouses (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  name TEXT NOT NULL,
  location TEXT NOT NULL,
  timezone TEXT NOT NULL,
  CONSTRAINT uq_warehouses_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT uq_warehouses_tenant_name UNIQUE (tenant_id, name),
  CONSTRAINT fk_warehouses_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT ck_warehouses_name CHECK (char_length(btrim(name)) > 0),
  CONSTRAINT ck_warehouses_location CHECK (char_length(btrim(location)) > 0),
  CONSTRAINT ck_warehouses_timezone CHECK (char_length(btrim(timezone)) > 0)
);

-- ---------------------------------------------------------------------------
-- zones
-- ---------------------------------------------------------------------------

CREATE TABLE zones (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  warehouse_id UUID NOT NULL,
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  zone_type TEXT NOT NULL,
  CONSTRAINT uq_zones_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT uq_zones_tenant_warehouse_code UNIQUE (tenant_id, warehouse_id, code),
  CONSTRAINT fk_zones_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT fk_zones_warehouse FOREIGN KEY (tenant_id, warehouse_id) REFERENCES warehouses (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT ck_zones_code CHECK (code = upper(code) AND code ~ '^[A-Z0-9_]{1,32}$'),
  CONSTRAINT ck_zones_name CHECK (char_length(btrim(name)) > 0),
  CONSTRAINT ck_zones_zone_type CHECK (zone_type IN (
    'receiving', 'storage', 'staging', 'shipping', 'dock', 'quarantine', 'exit'
  ))
);

CREATE INDEX idx_zones_tenant_warehouse
  ON zones (tenant_id, warehouse_id);

-- ---------------------------------------------------------------------------
-- products
-- ---------------------------------------------------------------------------

CREATE TABLE products (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  sku TEXT NOT NULL,
  name TEXT NOT NULL,
  category TEXT NOT NULL,
  unit_type TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_products_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT uq_products_tenant_sku UNIQUE (tenant_id, sku),
  CONSTRAINT fk_products_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT ck_products_sku CHECK (sku = upper(sku) AND char_length(sku) BETWEEN 1 AND 64),
  CONSTRAINT ck_products_name CHECK (char_length(btrim(name)) > 0),
  CONSTRAINT ck_products_category CHECK (char_length(btrim(category)) > 0),
  CONSTRAINT ck_products_unit_type CHECK (unit_type IN ('each', 'inner', 'case', 'pallet'))
);

CREATE INDEX idx_products_tenant_category
  ON products (tenant_id, category);

-- ---------------------------------------------------------------------------
-- items
-- ---------------------------------------------------------------------------

CREATE TABLE items (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  product_id UUID NOT NULL,
  warehouse_id UUID NOT NULL,
  current_zone_id UUID,
  parent_item_id UUID,
  serial_number TEXT,
  packaging_level TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'in_stock',
  last_seen_at TIMESTAMPTZ,
  CONSTRAINT uq_items_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT fk_items_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT fk_items_product FOREIGN KEY (tenant_id, product_id) REFERENCES products (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_items_warehouse FOREIGN KEY (tenant_id, warehouse_id) REFERENCES warehouses (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_items_zone FOREIGN KEY (tenant_id, current_zone_id) REFERENCES zones (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_items_parent FOREIGN KEY (tenant_id, parent_item_id) REFERENCES items (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT ck_items_serial CHECK (
    serial_number IS NULL OR char_length(btrim(serial_number)) > 0
  ),
  CONSTRAINT ck_items_packaging_level CHECK (packaging_level IN ('each', 'inner', 'case', 'pallet')),
  CONSTRAINT ck_items_status CHECK (status IN (
    'in_stock', 'in_transit', 'reserved', 'staged', 'exited', 'missing', 'quarantined', 'retired'
  )),
  CONSTRAINT ck_items_no_self_parent CHECK (parent_item_id IS NULL OR parent_item_id <> id)
);

CREATE UNIQUE INDEX uq_items_tenant_serial
  ON items (tenant_id, serial_number)
  WHERE serial_number IS NOT NULL;

CREATE INDEX idx_items_tenant_warehouse_status
  ON items (tenant_id, warehouse_id, status);

CREATE INDEX idx_items_tenant_zone
  ON items (tenant_id, current_zone_id);

CREATE INDEX idx_items_tenant_product
  ON items (tenant_id, product_id);

CREATE INDEX idx_items_tenant_parent
  ON items (tenant_id, parent_item_id)
  WHERE parent_item_id IS NOT NULL;

CREATE INDEX idx_items_tenant_last_seen
  ON items (tenant_id, last_seen_at DESC);

-- ---------------------------------------------------------------------------
-- rfid_tags
-- ---------------------------------------------------------------------------

CREATE TABLE rfid_tags (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  epc TEXT NOT NULL,
  item_id UUID,
  tag_status TEXT NOT NULL DEFAULT 'unassigned',
  assigned_at TIMESTAMPTZ,
  CONSTRAINT uq_rfid_tags_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT uq_rfid_tags_epc UNIQUE (epc),
  CONSTRAINT fk_rfid_tags_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT fk_rfid_tags_item FOREIGN KEY (tenant_id, item_id) REFERENCES items (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT ck_rfid_tags_epc CHECK (epc ~ '^[0-9A-F]{16,32}$' AND length(epc) % 2 = 0),
  CONSTRAINT ck_rfid_tags_status CHECK (tag_status IN (
    'unassigned', 'active', 'inactive', 'damaged', 'lost', 'retired'
  )),
  CONSTRAINT ck_rfid_tags_assignment CHECK (
    (item_id IS NULL AND assigned_at IS NULL AND tag_status = 'unassigned')
    OR (item_id IS NOT NULL AND assigned_at IS NOT NULL AND tag_status <> 'unassigned')
  )
);

CREATE UNIQUE INDEX uq_rfid_tags_one_active_per_item
  ON rfid_tags (tenant_id, item_id)
  WHERE tag_status = 'active' AND item_id IS NOT NULL;

CREATE INDEX idx_rfid_tags_tenant_item
  ON rfid_tags (tenant_id, item_id);

CREATE INDEX idx_rfid_tags_tenant_status
  ON rfid_tags (tenant_id, tag_status);

-- ---------------------------------------------------------------------------
-- readers
-- ---------------------------------------------------------------------------

CREATE TABLE readers (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  warehouse_id UUID NOT NULL,
  device_code TEXT NOT NULL,
  name TEXT NOT NULL,
  ip_address INET,
  reader_type TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'offline',
  last_heartbeat TIMESTAMPTZ,
  CONSTRAINT uq_readers_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT uq_readers_tenant_device_code UNIQUE (tenant_id, device_code),
  CONSTRAINT fk_readers_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT fk_readers_warehouse FOREIGN KEY (tenant_id, warehouse_id) REFERENCES warehouses (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT ck_readers_device_code CHECK (
    device_code = upper(device_code) AND device_code ~ '^[A-Z0-9_-]{1,64}$'
  ),
  CONSTRAINT ck_readers_name CHECK (char_length(btrim(name)) > 0),
  CONSTRAINT ck_readers_type CHECK (reader_type IN ('fixed', 'handheld', 'portal')),
  CONSTRAINT ck_readers_status CHECK (status IN ('online', 'offline', 'degraded', 'maintenance'))
);

CREATE INDEX idx_readers_tenant_warehouse_status
  ON readers (tenant_id, warehouse_id, status);

CREATE INDEX idx_readers_last_heartbeat
  ON readers (tenant_id, last_heartbeat DESC);

-- ---------------------------------------------------------------------------
-- antennas
-- ---------------------------------------------------------------------------

CREATE TABLE antennas (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  reader_id UUID NOT NULL,
  port_number SMALLINT NOT NULL,
  zone_id UUID NOT NULL,
  direction_role TEXT NOT NULL,
  CONSTRAINT uq_antennas_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT uq_antennas_reader_port UNIQUE (tenant_id, reader_id, port_number),
  CONSTRAINT fk_antennas_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT fk_antennas_reader FOREIGN KEY (tenant_id, reader_id) REFERENCES readers (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_antennas_zone FOREIGN KEY (tenant_id, zone_id) REFERENCES zones (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT ck_antennas_port CHECK (port_number BETWEEN 1 AND 32),
  CONSTRAINT ck_antennas_direction CHECK (direction_role IN (
    'entry', 'exit', 'bidirectional', 'inventory'
  ))
);

CREATE INDEX idx_antennas_tenant_zone
  ON antennas (tenant_id, zone_id);

-- ---------------------------------------------------------------------------
-- inventory_sessions
-- Created before raw_reads so session_id can reference a cycle count.
-- ---------------------------------------------------------------------------

CREATE TABLE inventory_sessions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  warehouse_id UUID NOT NULL,
  zone_id UUID NOT NULL,
  started_by UUID NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',
  expected_count INTEGER NOT NULL DEFAULT 0,
  matched_count INTEGER NOT NULL DEFAULT 0,
  started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  closed_at TIMESTAMPTZ,
  CONSTRAINT uq_inventory_sessions_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT fk_inventory_sessions_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT fk_inventory_sessions_warehouse FOREIGN KEY (tenant_id, warehouse_id) REFERENCES warehouses (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_inventory_sessions_zone FOREIGN KEY (tenant_id, zone_id) REFERENCES zones (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_inventory_sessions_started_by FOREIGN KEY (tenant_id, started_by) REFERENCES users (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT ck_inventory_sessions_status CHECK (status IN (
    'open', 'counting', 'reconciling', 'closed', 'cancelled'
  )),
  CONSTRAINT ck_inventory_sessions_counts CHECK (
    expected_count >= 0 AND matched_count >= 0
  ),
  CONSTRAINT ck_inventory_sessions_closed CHECK (
    (status IN ('closed', 'cancelled') AND closed_at IS NOT NULL AND closed_at >= started_at)
    OR (status IN ('open', 'counting', 'reconciling') AND closed_at IS NULL)
  )
);

CREATE INDEX idx_inventory_sessions_tenant_warehouse
  ON inventory_sessions (tenant_id, warehouse_id, status);

CREATE INDEX idx_inventory_sessions_tenant_started
  ON inventory_sessions (tenant_id, started_at DESC);

-- ---------------------------------------------------------------------------
-- raw_reads
-- antenna_port is the port reported by the reader. It is not a foreign key,
-- so a read is stored even when that port has no antenna row yet.
-- ---------------------------------------------------------------------------

CREATE TABLE raw_reads (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  epc TEXT NOT NULL,
  reader_id UUID NOT NULL,
  antenna_port SMALLINT NOT NULL,
  rssi SMALLINT NOT NULL,
  observed_at TIMESTAMPTZ NOT NULL,
  received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  session_id UUID,
  CONSTRAINT uq_raw_reads_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT fk_raw_reads_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT fk_raw_reads_reader FOREIGN KEY (tenant_id, reader_id) REFERENCES readers (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_raw_reads_session FOREIGN KEY (tenant_id, session_id) REFERENCES inventory_sessions (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT ck_raw_reads_epc CHECK (epc ~ '^[0-9A-F]{16,32}$' AND length(epc) % 2 = 0),
  CONSTRAINT ck_raw_reads_port CHECK (antenna_port BETWEEN 1 AND 32),
  CONSTRAINT ck_raw_reads_rssi CHECK (rssi BETWEEN -120 AND 0)
);

CREATE INDEX idx_raw_reads_tenant_observed
  ON raw_reads (tenant_id, observed_at DESC);

CREATE INDEX idx_raw_reads_tenant_epc_observed
  ON raw_reads (tenant_id, epc, observed_at DESC);

CREATE INDEX idx_raw_reads_tenant_reader_observed
  ON raw_reads (tenant_id, reader_id, observed_at DESC);

CREATE INDEX idx_raw_reads_tenant_session
  ON raw_reads (tenant_id, session_id)
  WHERE session_id IS NOT NULL;

-- ---------------------------------------------------------------------------
-- inventory_session_items
-- ---------------------------------------------------------------------------

CREATE TABLE inventory_session_items (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  session_id UUID NOT NULL,
  item_id UUID,
  epc TEXT NOT NULL,
  result_status TEXT NOT NULL,
  CONSTRAINT uq_inventory_session_items_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT uq_inventory_session_items_session_epc UNIQUE (tenant_id, session_id, epc),
  CONSTRAINT fk_inventory_session_items_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT fk_inventory_session_items_session FOREIGN KEY (tenant_id, session_id) REFERENCES inventory_sessions (tenant_id, id) ON DELETE CASCADE,
  CONSTRAINT fk_inventory_session_items_item FOREIGN KEY (tenant_id, item_id) REFERENCES items (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT ck_inventory_session_items_epc CHECK (
    epc ~ '^[0-9A-F]{16,32}$' AND length(epc) % 2 = 0
  ),
  CONSTRAINT ck_inventory_session_items_result CHECK (result_status IN (
    'matched', 'missing', 'unexpected'
  )),
  CONSTRAINT ck_inventory_session_items_item CHECK (
    (result_status = 'unexpected' AND item_id IS NULL)
    OR (result_status IN ('matched', 'missing') AND item_id IS NOT NULL)
  )
);

CREATE UNIQUE INDEX uq_inventory_session_items_session_item
  ON inventory_session_items (tenant_id, session_id, item_id)
  WHERE item_id IS NOT NULL;

CREATE INDEX idx_inventory_session_items_item
  ON inventory_session_items (tenant_id, item_id);

-- ---------------------------------------------------------------------------
-- exit_orders
-- ---------------------------------------------------------------------------

CREATE TABLE exit_orders (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  warehouse_id UUID NOT NULL,
  order_number TEXT NOT NULL,
  requester_id UUID NOT NULL,
  approver_id UUID,
  status TEXT NOT NULL DEFAULT 'draft',
  valid_from TIMESTAMPTZ NOT NULL,
  valid_until TIMESTAMPTZ NOT NULL,
  destination TEXT NOT NULL,
  CONSTRAINT uq_exit_orders_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT uq_exit_orders_tenant_number UNIQUE (tenant_id, order_number),
  CONSTRAINT fk_exit_orders_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT fk_exit_orders_warehouse FOREIGN KEY (tenant_id, warehouse_id) REFERENCES warehouses (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_exit_orders_requester FOREIGN KEY (tenant_id, requester_id) REFERENCES users (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_exit_orders_approver FOREIGN KEY (tenant_id, approver_id) REFERENCES users (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT ck_exit_orders_number CHECK (
    order_number = upper(order_number) AND char_length(order_number) BETWEEN 1 AND 64
  ),
  CONSTRAINT ck_exit_orders_status CHECK (status IN (
    'draft', 'pending', 'approved', 'rejected', 'in_progress', 'completed', 'cancelled', 'expired'
  )),
  CONSTRAINT ck_exit_orders_window CHECK (valid_until > valid_from),
  CONSTRAINT ck_exit_orders_destination CHECK (char_length(btrim(destination)) > 0),
  CONSTRAINT ck_exit_orders_distinct_approver CHECK (
    approver_id IS NULL OR approver_id <> requester_id
  ),
  CONSTRAINT ck_exit_orders_approval CHECK (
    (status IN ('approved', 'in_progress', 'completed') AND approver_id IS NOT NULL)
    OR (status IN ('draft', 'pending', 'rejected', 'cancelled', 'expired'))
  )
);

CREATE INDEX idx_exit_orders_tenant_status
  ON exit_orders (tenant_id, status, valid_until);

-- ---------------------------------------------------------------------------
-- exit_order_items
-- ---------------------------------------------------------------------------

CREATE TABLE exit_order_items (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  exit_order_id UUID NOT NULL,
  item_id UUID NOT NULL,
  epc TEXT NOT NULL,
  crossed_at TIMESTAMPTZ,
  CONSTRAINT uq_exit_order_items_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT uq_exit_order_items_order_item UNIQUE (tenant_id, exit_order_id, item_id),
  CONSTRAINT fk_exit_order_items_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT fk_exit_order_items_order FOREIGN KEY (tenant_id, exit_order_id) REFERENCES exit_orders (tenant_id, id) ON DELETE CASCADE,
  CONSTRAINT fk_exit_order_items_item FOREIGN KEY (tenant_id, item_id) REFERENCES items (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT ck_exit_order_items_epc CHECK (
    epc ~ '^[0-9A-F]{16,32}$' AND length(epc) % 2 = 0
  )
);

CREATE INDEX idx_exit_order_items_epc
  ON exit_order_items (tenant_id, epc);

CREATE INDEX idx_exit_order_items_crossed
  ON exit_order_items (tenant_id, exit_order_id)
  WHERE crossed_at IS NULL;

-- ---------------------------------------------------------------------------
-- business_events
-- Movement and exit facts. One row per business occurrence, linked back to
-- the item, zones, reader, and optional order, session, or raw read.
-- ---------------------------------------------------------------------------

CREATE TABLE business_events (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  event_type TEXT NOT NULL,
  item_id UUID,
  epc TEXT,
  warehouse_id UUID,
  from_zone_id UUID,
  to_zone_id UUID,
  reader_id UUID,
  actor_user_id UUID,
  exit_order_id UUID,
  inventory_session_id UUID,
  raw_read_id UUID,
  details JSONB NOT NULL DEFAULT '{}'::jsonb,
  occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_business_events_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT fk_business_events_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT fk_business_events_item FOREIGN KEY (tenant_id, item_id) REFERENCES items (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_business_events_warehouse FOREIGN KEY (tenant_id, warehouse_id) REFERENCES warehouses (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_business_events_from_zone FOREIGN KEY (tenant_id, from_zone_id) REFERENCES zones (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_business_events_to_zone FOREIGN KEY (tenant_id, to_zone_id) REFERENCES zones (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_business_events_reader FOREIGN KEY (tenant_id, reader_id) REFERENCES readers (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_business_events_actor FOREIGN KEY (tenant_id, actor_user_id) REFERENCES users (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_business_events_exit_order FOREIGN KEY (tenant_id, exit_order_id) REFERENCES exit_orders (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_business_events_session FOREIGN KEY (tenant_id, inventory_session_id) REFERENCES inventory_sessions (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_business_events_raw_read FOREIGN KEY (tenant_id, raw_read_id) REFERENCES raw_reads (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT ck_business_events_type CHECK (event_type IN (
    'movement',
    'zone_entry',
    'zone_exit',
    'authorized_exit',
    'unauthorized_exit',
    'inventory_variance',
    'tag_assigned',
    'status_change'
  )),
  CONSTRAINT ck_business_events_epc CHECK (
    epc IS NULL OR (epc ~ '^[0-9A-F]{16,32}$' AND length(epc) % 2 = 0)
  ),
  CONSTRAINT ck_business_events_details CHECK (jsonb_typeof(details) = 'object')
);

CREATE INDEX idx_business_events_tenant_occurred
  ON business_events (tenant_id, occurred_at DESC);

CREATE INDEX idx_business_events_tenant_type
  ON business_events (tenant_id, event_type, occurred_at DESC);

CREATE INDEX idx_business_events_tenant_item
  ON business_events (tenant_id, item_id, occurred_at DESC)
  WHERE item_id IS NOT NULL;

CREATE INDEX idx_business_events_tenant_epc
  ON business_events (tenant_id, epc, occurred_at DESC)
  WHERE epc IS NOT NULL;

-- ---------------------------------------------------------------------------
-- alerts
-- Unauthorized exits store the supporting reads and match result in evidence.
-- ---------------------------------------------------------------------------

CREATE TABLE alerts (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  alert_type TEXT NOT NULL,
  severity TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',
  warehouse_id UUID,
  zone_id UUID,
  item_id UUID,
  epc TEXT,
  reader_id UUID,
  business_event_id UUID,
  title TEXT NOT NULL,
  description TEXT NOT NULL,
  evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
  raised_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  acknowledged_by UUID,
  acknowledged_at TIMESTAMPTZ,
  resolved_by UUID,
  resolved_at TIMESTAMPTZ,
  CONSTRAINT uq_alerts_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT fk_alerts_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT fk_alerts_warehouse FOREIGN KEY (tenant_id, warehouse_id) REFERENCES warehouses (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_alerts_zone FOREIGN KEY (tenant_id, zone_id) REFERENCES zones (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_alerts_item FOREIGN KEY (tenant_id, item_id) REFERENCES items (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_alerts_reader FOREIGN KEY (tenant_id, reader_id) REFERENCES readers (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_alerts_event FOREIGN KEY (tenant_id, business_event_id) REFERENCES business_events (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_alerts_acknowledged_by FOREIGN KEY (tenant_id, acknowledged_by) REFERENCES users (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_alerts_resolved_by FOREIGN KEY (tenant_id, resolved_by) REFERENCES users (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT ck_alerts_type CHECK (alert_type IN (
    'unauthorized_exit', 'missing_item', 'unknown_epc', 'reader_offline', 'zone_mismatch'
  )),
  CONSTRAINT ck_alerts_severity CHECK (severity IN ('low', 'medium', 'high', 'critical')),
  CONSTRAINT ck_alerts_status CHECK (status IN ('open', 'acknowledged', 'resolved')),
  CONSTRAINT ck_alerts_title CHECK (char_length(btrim(title)) > 0),
  CONSTRAINT ck_alerts_description CHECK (char_length(btrim(description)) > 0),
  CONSTRAINT ck_alerts_epc CHECK (
    epc IS NULL OR (epc ~ '^[0-9A-F]{16,32}$' AND length(epc) % 2 = 0)
  ),
  CONSTRAINT ck_alerts_evidence CHECK (jsonb_typeof(evidence) = 'object'),
  CONSTRAINT ck_alerts_ack CHECK (
    (acknowledged_at IS NULL AND acknowledged_by IS NULL)
    OR (acknowledged_at IS NOT NULL AND acknowledged_by IS NOT NULL AND acknowledged_at >= raised_at)
  ),
  CONSTRAINT ck_alerts_resolved CHECK (
    (status = 'resolved' AND resolved_at IS NOT NULL AND resolved_by IS NOT NULL AND resolved_at >= raised_at)
    OR (status = 'open' AND resolved_at IS NULL AND resolved_by IS NULL AND acknowledged_at IS NULL)
    OR (status = 'acknowledged' AND resolved_at IS NULL AND resolved_by IS NULL AND acknowledged_at IS NOT NULL)
  )
);

CREATE INDEX idx_alerts_open
  ON alerts (tenant_id, severity, raised_at DESC)
  WHERE status = 'open';

CREATE INDEX idx_alerts_tenant_type
  ON alerts (tenant_id, alert_type, raised_at DESC);

CREATE INDEX idx_alerts_tenant_epc
  ON alerts (tenant_id, epc)
  WHERE epc IS NOT NULL;

-- ---------------------------------------------------------------------------
-- audit_logs
-- Append-only. The trigger below rejects UPDATE and DELETE.
-- ---------------------------------------------------------------------------

CREATE TABLE audit_logs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL,
  actor_user_id UUID,
  action TEXT NOT NULL,
  entity_type TEXT NOT NULL,
  entity_id UUID NOT NULL,
  old_values JSONB,
  new_values JSONB,
  ip_address INET,
  occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_audit_logs_tenant_id UNIQUE (tenant_id, id),
  CONSTRAINT fk_audit_logs_tenant FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT,
  CONSTRAINT fk_audit_logs_actor FOREIGN KEY (tenant_id, actor_user_id) REFERENCES users (tenant_id, id) ON DELETE RESTRICT,
  CONSTRAINT ck_audit_logs_action CHECK (char_length(btrim(action)) > 0),
  CONSTRAINT ck_audit_logs_entity_type CHECK (entity_type ~ '^[a-z_]{1,64}$'),
  CONSTRAINT ck_audit_logs_old_values CHECK (old_values IS NULL OR jsonb_typeof(old_values) = 'object'),
  CONSTRAINT ck_audit_logs_new_values CHECK (new_values IS NULL OR jsonb_typeof(new_values) = 'object')
);

CREATE INDEX idx_audit_logs_tenant_occurred
  ON audit_logs (tenant_id, occurred_at DESC);

CREATE INDEX idx_audit_logs_entity
  ON audit_logs (tenant_id, entity_type, entity_id, occurred_at DESC);

CREATE OR REPLACE FUNCTION nexus_prevent_audit_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  RAISE EXCEPTION 'audit_logs is immutable; % is not allowed', TG_OP
    USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER trg_audit_logs_immutable
  BEFORE UPDATE OR DELETE ON audit_logs
  FOR EACH ROW
  EXECUTE FUNCTION nexus_prevent_audit_mutation();

-- ---------------------------------------------------------------------------
-- Same-warehouse checks that composite tenant keys cannot express
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION nexus_enforce_item_location()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
  zone_warehouse UUID;
  parent_warehouse UUID;
BEGIN
  IF NEW.current_zone_id IS NOT NULL THEN
    SELECT z.warehouse_id
      INTO zone_warehouse
      FROM zones AS z
     WHERE z.id = NEW.current_zone_id
       AND z.tenant_id = NEW.tenant_id;

    IF zone_warehouse IS DISTINCT FROM NEW.warehouse_id THEN
      RAISE EXCEPTION 'item current_zone_id must belong to warehouse_id'
        USING ERRCODE = '23514';
    END IF;
  END IF;

  IF NEW.parent_item_id IS NOT NULL THEN
    SELECT i.warehouse_id
      INTO parent_warehouse
      FROM items AS i
     WHERE i.id = NEW.parent_item_id
       AND i.tenant_id = NEW.tenant_id;

    IF parent_warehouse IS DISTINCT FROM NEW.warehouse_id THEN
      RAISE EXCEPTION 'parent item must be in the same warehouse'
        USING ERRCODE = '23514';
    END IF;
  END IF;

  RETURN NEW;
END;
$$;

CREATE TRIGGER trg_items_location
  BEFORE INSERT OR UPDATE OF tenant_id, warehouse_id, current_zone_id, parent_item_id
  ON items
  FOR EACH ROW
  EXECUTE FUNCTION nexus_enforce_item_location();

CREATE OR REPLACE FUNCTION nexus_enforce_antenna_warehouse()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
  reader_warehouse UUID;
  zone_warehouse UUID;
BEGIN
  SELECT r.warehouse_id
    INTO reader_warehouse
    FROM readers AS r
   WHERE r.id = NEW.reader_id
     AND r.tenant_id = NEW.tenant_id;

  SELECT z.warehouse_id
    INTO zone_warehouse
    FROM zones AS z
   WHERE z.id = NEW.zone_id
     AND z.tenant_id = NEW.tenant_id;

  IF reader_warehouse IS NULL OR zone_warehouse IS NULL
     OR reader_warehouse IS DISTINCT FROM zone_warehouse THEN
    RAISE EXCEPTION 'antenna zone must belong to the reader warehouse'
      USING ERRCODE = '23514';
  END IF;

  RETURN NEW;
END;
$$;

CREATE TRIGGER trg_antennas_warehouse
  BEFORE INSERT OR UPDATE OF tenant_id, reader_id, zone_id
  ON antennas
  FOR EACH ROW
  EXECUTE FUNCTION nexus_enforce_antenna_warehouse();

CREATE OR REPLACE FUNCTION nexus_enforce_session_zone()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
  zone_warehouse UUID;
BEGIN
  SELECT z.warehouse_id
    INTO zone_warehouse
    FROM zones AS z
   WHERE z.id = NEW.zone_id
     AND z.tenant_id = NEW.tenant_id;

  IF zone_warehouse IS DISTINCT FROM NEW.warehouse_id THEN
    RAISE EXCEPTION 'inventory session zone must belong to warehouse_id'
      USING ERRCODE = '23514';
  END IF;

  RETURN NEW;
END;
$$;

CREATE TRIGGER trg_inventory_sessions_zone
  BEFORE INSERT OR UPDATE OF tenant_id, warehouse_id, zone_id
  ON inventory_sessions
  FOR EACH ROW
  EXECUTE FUNCTION nexus_enforce_session_zone();

COMMENT ON TABLE tenants IS 'Customer account. All operational rows belong to one tenant.';
COMMENT ON TABLE users IS 'People who sign in or badge into a tenant. Email is unique per tenant.';
COMMENT ON TABLE warehouses IS 'Physical site operated by a tenant.';
COMMENT ON TABLE zones IS 'Named area inside a warehouse, including the exit gate.';
COMMENT ON TABLE products IS 'SKU catalog. Items are serialized instances of a product.';
COMMENT ON TABLE items IS 'Serialized handling unit. parent_item_id nests each < case < pallet.';
COMMENT ON TABLE rfid_tags IS 'EPC tag. EPC is globally unique. One active tag per item.';
COMMENT ON TABLE readers IS 'Fixed, handheld, or portal RFID reader.';
COMMENT ON TABLE antennas IS 'Reader port aimed at one zone, with a direction role.';
COMMENT ON TABLE raw_reads IS 'Ingested tag observations. session_id is set during a cycle count.';
COMMENT ON TABLE inventory_sessions IS 'Zone cycle count started by a user.';
COMMENT ON TABLE inventory_session_items IS 'Expected, matched, missing, or unexpected EPC in a cycle count.';
COMMENT ON TABLE exit_orders IS 'Approved window during which listed items may leave a warehouse.';
COMMENT ON TABLE exit_order_items IS 'Item authorized on an exit order. crossed_at is set at the gate.';
COMMENT ON TABLE business_events IS 'Movement, zone transition, authorized exit, and unauthorized exit facts.';
COMMENT ON TABLE alerts IS 'Operational alerts. evidence holds reads, RSSI, zone, and exit-order match results.';
COMMENT ON COLUMN alerts.evidence IS 'JSON object. Unauthorized exit evidence includes reader_id, antenna_port, rssi, epc, observed_at, zone_id, exit_order_id, and raw_read_ids.';
COMMENT ON TABLE audit_logs IS 'Append-only record of who changed which entity. UPDATE and DELETE are rejected.';
COMMENT ON COLUMN raw_reads.session_id IS 'inventory_sessions.id when the observation was captured during a cycle count.';

-- ---------------------------------------------------------------------------
-- Demo seed
-- 1 tenant, 1 warehouse, 4 zones, 5 products, 10 items, 10 EPC tags.
-- Fixed UUIDs so a demo app can refer to them.
-- ---------------------------------------------------------------------------

INSERT INTO tenants (id, name, plan_type, status, created_at)
VALUES (
  '11111111-1111-4111-8111-111111111111',
  'Nexus Demo',
  'enterprise',
  'active',
  '2026-01-15 08:00:00+00'
);

INSERT INTO warehouses (id, tenant_id, name, location, timezone)
VALUES (
  '22222222-2222-4222-8222-222222222222',
  '11111111-1111-4111-8111-111111111111',
  'Demo Distribution Center',
  '100 Logistics Way',
  'UTC'
);

INSERT INTO zones (id, tenant_id, warehouse_id, code, name, zone_type)
VALUES
  (
    '33333333-3333-4333-8333-333333333301',
    '11111111-1111-4111-8111-111111111111',
    '22222222-2222-4222-8222-222222222222',
    'RCV', 'Receiving', 'receiving'
  ),
  (
    '33333333-3333-4333-8333-333333333302',
    '11111111-1111-4111-8111-111111111111',
    '22222222-2222-4222-8222-222222222222',
    'STO', 'Bulk Storage', 'storage'
  ),
  (
    '33333333-3333-4333-8333-333333333303',
    '11111111-1111-4111-8111-111111111111',
    '22222222-2222-4222-8222-222222222222',
    'STG', 'Outbound Staging', 'staging'
  ),
  (
    '33333333-3333-4333-8333-333333333304',
    '11111111-1111-4111-8111-111111111111',
    '22222222-2222-4222-8222-222222222222',
    'EXT', 'Exit Gate', 'exit'
  );

INSERT INTO products (id, tenant_id, sku, name, category, unit_type, created_at)
VALUES
  (
    '44444444-4444-4444-8444-444444444401',
    '11111111-1111-4111-8111-111111111111',
    'NX-1001', 'Temperature Sensor', 'Electronics', 'each',
    '2026-02-01 08:00:00+00'
  ),
  (
    '44444444-4444-4444-8444-444444444402',
    '11111111-1111-4111-8111-111111111111',
    'NX-1002', 'Motor Controller', 'Electronics', 'each',
    '2026-02-01 08:00:00+00'
  ),
  (
    '44444444-4444-4444-8444-444444444403',
    '11111111-1111-4111-8111-111111111111',
    'NX-2001', 'Shipper Carton', 'Packaging', 'case',
    '2026-02-01 08:00:00+00'
  ),
  (
    '44444444-4444-4444-8444-444444444404',
    '11111111-1111-4111-8111-111111111111',
    'NX-3001', 'Safety Helmet', 'Safety', 'each',
    '2026-02-01 08:00:00+00'
  ),
  (
    '44444444-4444-4444-8444-444444444405',
    '11111111-1111-4111-8111-111111111111',
    'NX-4001', 'Standard Pallet', 'Packaging', 'pallet',
    '2026-02-01 08:00:00+00'
  );

INSERT INTO items (
  id, tenant_id, product_id, warehouse_id, current_zone_id, parent_item_id,
  serial_number, packaging_level, status, last_seen_at
)
VALUES
  (
    '55555555-5555-4555-8555-555555555501',
    '11111111-1111-4111-8111-111111111111',
    '44444444-4444-4444-8444-444444444405',
    '22222222-2222-4222-8222-222222222222',
    '33333333-3333-4333-8333-333333333302',
    NULL,
    'SN-0001', 'pallet', 'in_stock', '2026-12-01 07:40:00+00'
  ),
  (
    '55555555-5555-4555-8555-555555555502',
    '11111111-1111-4111-8111-111111111111',
    '44444444-4444-4444-8444-444444444403',
    '22222222-2222-4222-8222-222222222222',
    '33333333-3333-4333-8333-333333333302',
    '55555555-5555-4555-8555-555555555501',
    'SN-0002', 'case', 'in_stock', '2026-12-01 07:41:00+00'
  ),
  (
    '55555555-5555-4555-8555-555555555503',
    '11111111-1111-4111-8111-111111111111',
    '44444444-4444-4444-8444-444444444403',
    '22222222-2222-4222-8222-222222222222',
    '33333333-3333-4333-8333-333333333302',
    '55555555-5555-4555-8555-555555555501',
    'SN-0003', 'case', 'in_stock', '2026-12-01 07:41:00+00'
  ),
  (
    '55555555-5555-4555-8555-555555555504',
    '11111111-1111-4111-8111-111111111111',
    '44444444-4444-4444-8444-444444444401',
    '22222222-2222-4222-8222-222222222222',
    '33333333-3333-4333-8333-333333333302',
    '55555555-5555-4555-8555-555555555502',
    'SN-0004', 'each', 'in_stock', '2026-12-01 07:42:00+00'
  ),
  (
    '55555555-5555-4555-8555-555555555505',
    '11111111-1111-4111-8111-111111111111',
    '44444444-4444-4444-8444-444444444401',
    '22222222-2222-4222-8222-222222222222',
    '33333333-3333-4333-8333-333333333302',
    '55555555-5555-4555-8555-555555555502',
    'SN-0005', 'each', 'in_stock', '2026-12-01 07:42:00+00'
  ),
  (
    '55555555-5555-4555-8555-555555555506',
    '11111111-1111-4111-8111-111111111111',
    '44444444-4444-4444-8444-444444444401',
    '22222222-2222-4222-8222-222222222222',
    '33333333-3333-4333-8333-333333333302',
    '55555555-5555-4555-8555-555555555503',
    'SN-0006', 'each', 'in_stock', '2026-12-01 07:42:00+00'
  ),
  (
    '55555555-5555-4555-8555-555555555507',
    '11111111-1111-4111-8111-111111111111',
    '44444444-4444-4444-8444-444444444402',
    '22222222-2222-4222-8222-222222222222',
    '33333333-3333-4333-8333-333333333301',
    NULL,
    'SN-0007', 'each', 'in_stock', '2026-12-01 08:10:00+00'
  ),
  (
    '55555555-5555-4555-8555-555555555508',
    '11111111-1111-4111-8111-111111111111',
    '44444444-4444-4444-8444-444444444402',
    '22222222-2222-4222-8222-222222222222',
    '33333333-3333-4333-8333-333333333303',
    NULL,
    'SN-0008', 'each', 'staged', '2026-12-01 09:15:00+00'
  ),
  (
    '55555555-5555-4555-8555-555555555509',
    '11111111-1111-4111-8111-111111111111',
    '44444444-4444-4444-8444-444444444404',
    '22222222-2222-4222-8222-222222222222',
    '33333333-3333-4333-8333-333333333303',
    NULL,
    'SN-0009', 'each', 'staged', '2026-12-01 09:16:00+00'
  ),
  (
    '55555555-5555-4555-8555-555555555510',
    '11111111-1111-4111-8111-111111111111',
    '44444444-4444-4444-8444-444444444404',
    '22222222-2222-4222-8222-222222222222',
    '33333333-3333-4333-8333-333333333304',
    NULL,
    'SN-0010', 'each', 'in_transit', '2026-12-01 10:02:00+00'
  );

INSERT INTO rfid_tags (id, tenant_id, epc, item_id, tag_status, assigned_at)
VALUES
  (
    '66666666-6666-4666-8666-666666666601',
    '11111111-1111-4111-8111-111111111111',
    '3014A1B2C3D4E5F600000001',
    '55555555-5555-4555-8555-555555555501',
    'active', '2026-11-15 09:00:00+00'
  ),
  (
    '66666666-6666-4666-8666-666666666602',
    '11111111-1111-4111-8111-111111111111',
    '3014A1B2C3D4E5F600000002',
    '55555555-5555-4555-8555-555555555502',
    'active', '2026-11-15 09:00:00+00'
  ),
  (
    '66666666-6666-4666-8666-666666666603',
    '11111111-1111-4111-8111-111111111111',
    '3014A1B2C3D4E5F600000003',
    '55555555-5555-4555-8555-555555555503',
    'active', '2026-11-15 09:00:00+00'
  ),
  (
    '66666666-6666-4666-8666-666666666604',
    '11111111-1111-4111-8111-111111111111',
    '3014A1B2C3D4E5F600000004',
    '55555555-5555-4555-8555-555555555504',
    'active', '2026-11-15 09:00:00+00'
  ),
  (
    '66666666-6666-4666-8666-666666666605',
    '11111111-1111-4111-8111-111111111111',
    '3014A1B2C3D4E5F600000005',
    '55555555-5555-4555-8555-555555555505',
    'active', '2026-11-15 09:00:00+00'
  ),
  (
    '66666666-6666-4666-8666-666666666606',
    '11111111-1111-4111-8111-111111111111',
    '3014A1B2C3D4E5F600000006',
    '55555555-5555-4555-8555-555555555506',
    'active', '2026-11-15 09:00:00+00'
  ),
  (
    '66666666-6666-4666-8666-666666666607',
    '11111111-1111-4111-8111-111111111111',
    '3014A1B2C3D4E5F600000007',
    '55555555-5555-4555-8555-555555555507',
    'active', '2026-11-15 09:00:00+00'
  ),
  (
    '66666666-6666-4666-8666-666666666608',
    '11111111-1111-4111-8111-111111111111',
    '3014A1B2C3D4E5F600000008',
    '55555555-5555-4555-8555-555555555508',
    'active', '2026-11-15 09:00:00+00'
  ),
  (
    '66666666-6666-4666-8666-666666666609',
    '11111111-1111-4111-8111-111111111111',
    '3014A1B2C3D4E5F600000009',
    '55555555-5555-4555-8555-555555555509',
    'active', '2026-11-15 09:00:00+00'
  ),
  (
    '66666666-6666-4666-8666-666666666610',
    '11111111-1111-4111-8111-111111111111',
    '3014A1B2C3D4E5F60000000A',
    '55555555-5555-4555-8555-555555555510',
    'active', '2026-11-15 09:00:00+00'
  );

COMMIT;
