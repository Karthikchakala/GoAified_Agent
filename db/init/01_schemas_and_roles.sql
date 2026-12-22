-- =============================================================================
-- 01_schemas_and_roles.sql
-- Sets up pgvector extension, dual schemas (`hr_it` and `rag`), tables, and
-- least-privilege database roles for the Deskline HR & IT Helpdesk Agent.
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS vector;

-- Separate schemas for relational HR/IT data and vector RAG knowledge base
CREATE SCHEMA IF NOT EXISTS hr_it;
CREATE SCHEMA IF NOT EXISTS rag;

-- -----------------------------------------------------------------------------
-- Schema: hr_it (Employee Directory, Leave Balances, IT Assets, Tickets)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS hr_it.employees (
    employee_id   VARCHAR(16) PRIMARY KEY,
    full_name     VARCHAR(120) NOT NULL,
    department    VARCHAR(80)  NOT NULL,
    role_title    VARCHAR(120) NOT NULL,
    manager_id    VARCHAR(16)  REFERENCES hr_it.employees(employee_id),
    location      VARCHAR(80)  NOT NULL,
    work_mode     VARCHAR(32)  NOT NULL CHECK (work_mode IN ('Hybrid', 'Remote', 'Onsite')),
    work_email    VARCHAR(160) NOT NULL UNIQUE,
    hire_date     DATE         NOT NULL,
    status        VARCHAR(24)  NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'On Leave', 'Inactive')),
    -- Sensitive columns intentionally excluded from MCP tool projections
    compensation_band VARCHAR(24) NOT NULL,
    gov_id_last4      VARCHAR(4)  NOT NULL
);

CREATE TABLE IF NOT EXISTS hr_it.leave_balances (
    employee_id     VARCHAR(16)  NOT NULL REFERENCES hr_it.employees(employee_id) ON DELETE CASCADE,
    leave_year      INTEGER      NOT NULL,
    annual_total    NUMERIC(4,1) NOT NULL,
    annual_used     NUMERIC(4,1) NOT NULL,
    sick_total      NUMERIC(4,1) NOT NULL,
    sick_used       NUMERIC(4,1) NOT NULL,
    casual_total    NUMERIC(4,1) NOT NULL,
    casual_used     NUMERIC(4,1) NOT NULL,
    carry_forward   NUMERIC(4,1) NOT NULL DEFAULT 0,
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    PRIMARY KEY (employee_id, leave_year)
);

CREATE TABLE IF NOT EXISTS hr_it.it_assets (
    asset_id        VARCHAR(24)  PRIMARY KEY,
    employee_id     VARCHAR(16)  NOT NULL REFERENCES hr_it.employees(employee_id) ON DELETE CASCADE,
    asset_type      VARCHAR(40)  NOT NULL CHECK (asset_type IN ('Laptop', 'Monitor', 'Dock', 'Headset', 'Phone', 'Keyboard')),
    manufacturer    VARCHAR(60)  NOT NULL,
    model           VARCHAR(120) NOT NULL,
    serial_number   VARCHAR(80)  NOT NULL UNIQUE,
    assigned_date   DATE         NOT NULL,
    warranty_expiry DATE         NOT NULL,
    condition       VARCHAR(32)  NOT NULL DEFAULT 'Good'
);

CREATE SEQUENCE IF NOT EXISTS hr_it.ticket_number_seq START WITH 1001 INCREMENT BY 1;

CREATE TABLE IF NOT EXISTS hr_it.tickets (
    ticket_id    VARCHAR(16) PRIMARY KEY
                 DEFAULT ('HD-' || nextval('hr_it.ticket_number_seq')::TEXT),
    employee_id  VARCHAR(16)  NOT NULL REFERENCES hr_it.employees(employee_id),
    category     VARCHAR(8)   NOT NULL CHECK (category IN ('HR', 'IT')),
    priority     VARCHAR(8)   NOT NULL CHECK (priority IN ('Low', 'Medium', 'High')),
    subject      VARCHAR(160) NOT NULL,
    description  TEXT         NOT NULL,
    status       VARCHAR(24)  NOT NULL DEFAULT 'Open' CHECK (status IN ('Open', 'In Progress', 'Resolved', 'Closed')),
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_leave_balances_employee ON hr_it.leave_balances(employee_id);
CREATE INDEX IF NOT EXISTS idx_it_assets_employee ON hr_it.it_assets(employee_id);
CREATE INDEX IF NOT EXISTS idx_tickets_employee ON hr_it.tickets(employee_id);
CREATE INDEX IF NOT EXISTS idx_tickets_created_at ON hr_it.tickets(created_at DESC);

-- -----------------------------------------------------------------------------
-- Schema: rag (Policy Document Chunks + pgvector 384-dim embeddings)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS rag.policy_chunks (
    chunk_id       BIGSERIAL PRIMARY KEY,
    source_file    VARCHAR(160) NOT NULL,
    section_title  VARCHAR(240) NOT NULL,
    chunk_index    INTEGER      NOT NULL,
    content        TEXT         NOT NULL,
    content_hash   CHAR(64)     NOT NULL,
    embedding      vector(384)  NOT NULL,
    metadata       JSONB        NOT NULL DEFAULT '{}'::JSONB,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (source_file, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_policy_chunks_source ON rag.policy_chunks(source_file);
-- HNSW cosine index performs well even on small-to-medium policy corpora without training lists
CREATE INDEX IF NOT EXISTS idx_policy_chunks_embedding
    ON rag.policy_chunks USING hnsw (embedding vector_cosine_ops);

-- -----------------------------------------------------------------------------
-- Least-Privilege Roles
-- -----------------------------------------------------------------------------

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'mcp_readonly') THEN
        CREATE ROLE mcp_readonly WITH LOGIN PASSWORD 'mcp_readonly_change_me';
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'ticket_writer') THEN
        CREATE ROLE ticket_writer WITH LOGIN PASSWORD 'ticket_writer_change_me';
    END IF;
END
$$;

-- Revoke broad public defaults
REVOKE ALL ON SCHEMA hr_it FROM PUBLIC;
REVOKE ALL ON SCHEMA rag FROM PUBLIC;

-- mcp_readonly: strictly SELECT on non-sensitive employee columns, leave, and IT assets ONLY
GRANT USAGE ON SCHEMA hr_it TO mcp_readonly;
GRANT SELECT (
    employee_id, full_name, department, role_title,
    manager_id, location, work_mode, hire_date, status
) ON TABLE hr_it.employees TO mcp_readonly;
GRANT SELECT ON TABLE hr_it.leave_balances TO mcp_readonly;
GRANT SELECT ON TABLE hr_it.it_assets TO mcp_readonly;
-- Explicitly forbid writes or access to tickets/rag for mcp_readonly
REVOKE ALL ON TABLE hr_it.tickets FROM mcp_readonly;
REVOKE ALL ON SCHEMA rag FROM mcp_readonly;

-- ticket_writer: strictly SELECT + INSERT on hr_it.tickets and sequence usage
-- (plus read-only FK existence check on employee_id column only)
GRANT USAGE ON SCHEMA hr_it TO ticket_writer;
GRANT SELECT, INSERT ON TABLE hr_it.tickets TO ticket_writer;
GRANT USAGE, SELECT ON SEQUENCE hr_it.ticket_number_seq TO ticket_writer;
GRANT SELECT (employee_id) ON TABLE hr_it.employees TO ticket_writer;
REVOKE ALL ON TABLE hr_it.leave_balances FROM ticket_writer;
REVOKE ALL ON TABLE hr_it.it_assets FROM ticket_writer;
REVOKE ALL ON SCHEMA rag FROM ticket_writer;
