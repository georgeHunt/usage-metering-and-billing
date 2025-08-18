import argparse, csv, sqlite3, os, random
from datetime import datetime, timedelta

def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS tenants (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  country_code TEXT NOT NULL,
  vat_rate REAL NOT NULL
);

-- Tiered pricing per feature.
-- Example: api_calls tiers -> 10k free, next 90k 0.0008, >100k 0.0005
CREATE TABLE IF NOT EXISTS rate_card (
  feature TEXT NOT NULL,
  tier_order INTEGER NOT NULL,
  threshold INTEGER NOT NULL,        -- cumulative upper bound of tier (units)
  price_per_unit REAL NOT NULL,      -- price applied within this tier
  PRIMARY KEY (feature, tier_order)
);

CREATE TABLE IF NOT EXISTS usage_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  org_id TEXT NOT NULL,
  ts TEXT NOT NULL,                  -- ISO8601
  feature TEXT NOT NULL,
  units INTEGER NOT NULL CHECK (units >= 0),
  FOREIGN KEY (org_id) REFERENCES tenants(id)
);
"""

def init_db(conn: sqlite3.Connection):
    cur = conn.cursor()
    cur.executescript(SCHEMA)
    conn.commit()

def seed_tenants_and_ratecard(conn: sqlite3.Connection):
    cur = conn.cursor()
    # Idempotent-ish inserts
    tenants = [
        ("org_gb", "Acme GB", "GB", 0.20),
        ("org_fr", "Acme FR", "FR", 0.20),
        ("org_ie", "Acme IE", "IE", 0.23),
    ]
    for t in tenants:
        cur.execute(
            "INSERT OR IGNORE INTO tenants(id,name,country_code,vat_rate) VALUES(?,?,?,?)", t
        )

    tiers = [
        ("api_calls", 1, 10_000, 0.00),
        ("api_calls", 2, 100_000, 0.0008),
        ("api_calls", 3, 2_147_483_647, 0.0005),
    ]
    for rc in tiers:
        cur.execute(
            "INSERT OR IGNORE INTO rate_card(feature,tier_order,threshold,price_per_unit) VALUES(?,?,?,?)",
            rc,
        )

    conn.commit()

def gen_sample(conn: sqlite3.Connection, days: int, seed: int):
    rng = random.Random(seed)
    cur = conn.cursor()
    seed_tenants_and_ratecard(conn)

    orgs = [r["id"] for r in cur.execute("SELECT id FROM tenants").fetchall()]
    features = ["api_calls", "reports_run"]

    today = datetime.utcnow().date()
    start = today - timedelta(days=days-1)
    rows = []
    for d in range(days):
        day = start + timedelta(days=d)
        # midday timestamps for simplicity
        ts = datetime(day.year, day.month, day.day, 12, 0, 0).isoformat()
        for org in orgs:
            # per-feature random-ish units
            api = max(0, int(rng.gauss(15_000 if org.endswith("gb") else 8_000, 3_000)))
            reports = max(0, int(rng.gauss(120 if org.endswith("gb") else 80, 25)))
            rows.append((org, ts, "api_calls", api))
            rows.append((org, ts, "reports_run", reports))

    cur.executemany(
        "INSERT INTO usage_events(org_id, ts, feature, units) VALUES (?,?,?,?)", rows
    )
    conn.commit()

def report_daily_usage(conn: sqlite3.Connection, start: str, end: str, out_path: str | None):
    start_dt = datetime.fromisoformat(start).date()
    end_dt = datetime.fromisoformat(end).date()
    end_exclusive = end_dt + timedelta(days=1)

    sql = """
    SELECT
      ue.org_id,
      date(ue.ts) AS day,
      ue.feature,
      SUM(ue.units) AS units
    FROM usage_events ue
    WHERE ue.ts >= ? AND ue.ts < ?
    GROUP BY ue.org_id, day, ue.feature
    ORDER BY ue.org_id, day, ue.feature;
    """
    cur = conn.cursor()
    rows = cur.execute(sql, (start_dt.isoformat(), end_exclusive.isoformat())).fetchall()

    headers = ["org_id", "day", "feature", "units"]
    if out_path:
        with open(out_path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(headers)
            for r in rows:
                w.writerow([r["org_id"], r["day"], r["feature"], r["units"]])
    else:
        w = csv.writer(os.sys.stdout)
        w.writerow(headers)
        for r in rows:
            w.writerow([r["org_id"], r["day"], r["feature"], r["units"]])

def main():
    p = argparse.ArgumentParser(description="Usage metering demo (SQLite, stdlib only)")
    p.add_argument("--db", default="demo.db", help="SQLite file (default: demo.db)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s_init = sub.add_parser("init", help="Create schema")
    s_gen = sub.add_parser("gen-sample", help="Seed tenants, rate card, and synthetic usage")
    s_gen.add_argument("--days", type=int, default=14)
    s_gen.add_argument("--seed", type=int, default=42)
    s_report = sub.add_parser("report", help="Daily usage CSV")
    s_report.add_argument("--from", dest="start", required=True, help="YYYY-MM-DD")
    s_report.add_argument("--to", dest="end", required=True, help="YYYY-MM-DD")
    s_report.add_argument("--out", dest="out", default=None, help="Output CSV path (default stdout)")

    args = p.parse_args()
    conn = connect(args.db)

    if args.cmd == "init":
        init_db(conn)
        print(f"Created schema in {args.db}")
    elif args.cmd == "gen-sample":
        init_db(conn)
        gen_sample(conn, days=args.days, seed=args.seed)
        print(f"Seeded sample data into {args.db} for {args.days} day(s).")
    elif args.cmd == "report":
        report_daily_usage(conn, start=args.start, end=args.end, out_path=args.out)
    else:
        p.error("Unknown command")

if __name__ == "__main__":
    main()
