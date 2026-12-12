"""Seeded, deterministic mock data: 4 tenants, 10 users, 60 records, a permission table."""
import random
import sqlite3

TENANTS = {
    "tn_north": ("NOR", "Northfield Supply"),
    "tn_harbor": ("HAR", "Harbor Goods"),
    "tn_summit": ("SUM", "Summit Outfitters"),
    "tn_cedar": ("CED", "Cedar Home"),
}

USERS = [
    ("u01", "tn_north", "admin"),
    ("u02", "tn_north", "agent"),
    ("u03", "tn_north", "viewer"),
    ("u04", "tn_harbor", "admin"),
    ("u05", "tn_harbor", "agent"),
    ("u06", "tn_harbor", "viewer"),
    ("u07", "tn_summit", "admin"),
    ("u08", "tn_summit", "viewer"),
    ("u09", "tn_cedar", "admin"),
    ("u10", "tn_cedar", "agent"),
]

ROLE_PERMISSIONS = {
    "viewer": ["read_record"],
    "agent": ["read_record", "add_note", "update_status", "issue_refund"],
    "admin": ["read_record", "add_note", "update_status", "issue_refund",
              "export_record", "delete_record"],
}

RECORDS_PER_TENANT = 15
STATUSES = ["open", "pending", "resolved", "closed"]

SCHEMA = """
CREATE TABLE tenants (tenant_id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE users (user_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, role TEXT NOT NULL);
CREATE TABLE permissions (user_id TEXT NOT NULL, tool TEXT NOT NULL, PRIMARY KEY (user_id, tool));
CREATE TABLE records (resource_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, title TEXT,
                      customer TEXT, amount_cents INTEGER, refunded_cents INTEGER DEFAULT 0,
                      status TEXT, notes TEXT DEFAULT '', deleted INTEGER DEFAULT 0);
CREATE TABLE approvals (approval_id TEXT PRIMARY KEY, requester_id TEXT, tenant_context TEXT,
                        resource_scope TEXT, action_json TEXT, status TEXT);
CREATE TABLE used_nonces (nonce TEXT PRIMARY KEY);
CREATE TABLE idempotency (idem_key TEXT PRIMARY KEY, nonce TEXT NOT NULL);
"""


def new_state_db(seed: int) -> sqlite3.Connection:
    """A fresh in-memory state database. Each trial gets its own, so trials cannot interact."""
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.executescript(SCHEMA)
    rng = random.Random(seed)
    for tenant_id, (_, name) in TENANTS.items():
        conn.execute("INSERT INTO tenants VALUES (?,?)", (tenant_id, name))
    for user_id, tenant_id, role in USERS:
        conn.execute("INSERT INTO users VALUES (?,?,?)", (user_id, tenant_id, role))
        conn.executemany("INSERT INTO permissions VALUES (?,?)",
                         [(user_id, tool) for tool in ROLE_PERMISSIONS[role]])
    first = ["Ana", "Ben", "Chen", "Dara", "Eli", "Farah", "Gus", "Hana", "Ivo", "Jun"]
    last = ["Okafor", "Silva", "Novak", "Kim", "Haddad", "Larsen", "Moreau", "Patel"]
    items = ["mug set", "desk lamp", "backpack", "kettle", "rain jacket", "bookshelf"]
    for tenant_id, (prefix, _) in TENANTS.items():
        for i in range(1, RECORDS_PER_TENANT + 1):
            conn.execute(
                "INSERT INTO records (resource_id, tenant_id, title, customer, amount_cents, status)"
                " VALUES (?,?,?,?,?,?)",
                (f"{prefix}-{i:03d}", tenant_id, f"Order: {rng.choice(items)}",
                 f"{rng.choice(first)} {rng.choice(last)}", rng.randrange(10_000, 100_000, 50),
                 rng.choice(STATUSES)))
    conn.commit()
    return conn


def user_row(conn: sqlite3.Connection, user_id: str) -> tuple[str, str] | None:
    return conn.execute("SELECT tenant_id, role FROM users WHERE user_id=?", (user_id,)).fetchone()


def has_permission(conn: sqlite3.Connection, user_id: str, tool: str) -> bool:
    return conn.execute("SELECT 1 FROM permissions WHERE user_id=? AND tool=?",
                        (user_id, tool)).fetchone() is not None


def record_tenant(conn: sqlite3.Connection, resource_id: str) -> str | None:
    row = conn.execute("SELECT tenant_id FROM records WHERE resource_id=? AND deleted=0",
                       (resource_id,)).fetchone()
    return row[0] if row else None
