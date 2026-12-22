#!/bin/sh
set -eu

# Sync least-privilege role passwords from container environment variables on fresh init.
MCP_RO_PW="${MCP_READONLY_PASSWORD:-mcp_readonly_change_me}"
TK_WR_PW="${TICKET_WRITER_PASSWORD:-ticket_writer_change_me}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v mcp_ro_pw="$MCP_RO_PW" \
  -v tk_wr_pw="$TK_WR_PW" <<'EOSQL'
ALTER ROLE mcp_readonly WITH LOGIN PASSWORD :'mcp_ro_pw';
ALTER ROLE ticket_writer WITH LOGIN PASSWORD :'tk_wr_pw';
EOSQL
