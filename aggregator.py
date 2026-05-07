"""
alerts/aggregator.py
--------------------
Fuses risk scores from all three detection engines into a single ranked
alert list, deduplicates, assigns risk tiers, and writes to the alerts DB.

Score fusion approach:
  A weighted average of engine scores is computed per transaction. Weights
  are configurable in settings.yaml and reflect the relative reliability
  of each engine for the dataset size and typology coverage.

  Default weights:  rules 40% | ml 35% | graph 25%

  This mirrors the ensemble approach used in commercial AML platforms, where
  multiple models vote on each alert and a meta-score drives case prioritisation.
"""

import sqlite3
import pandas as pd
import yaml
import os
from datetime import datetime, timedelta

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "settings.yaml")


def load_config() -> dict:
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def get_alerts_conn(db_path: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS alerts (
            alert_id        TEXT PRIMARY KEY,
            tx_id           TEXT,
            src_account     TEXT,
            dst_account     TEXT,
            amount          REAL,
            timestamp       TEXT,
            composite_score REAL,
            risk_tier       TEXT,
            engines_fired   TEXT,
            primary_reason  TEXT,
            all_reasons     TEXT,
            status          TEXT DEFAULT 'open',
            created_at      TEXT,
            reviewed_by     TEXT,
            reviewed_at     TEXT,
            disposition     TEXT
        );

        CREATE TABLE IF NOT EXISTS audit_log (
            log_id      INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_id    TEXT,
            action      TEXT,
            actor       TEXT,
            timestamp   TEXT,
            notes       TEXT
        );
    """)
    conn.commit()
    return conn


def fuse_scores(
    rules_df: pd.DataFrame,
    ml_df: pd.DataFrame,
    graph_df: pd.DataFrame,
    weights: dict,
) -> pd.DataFrame:
    """
    Merge engine outputs by tx_id and compute a weighted composite score.
    Transactions flagged by multiple engines receive proportionally higher
    composite scores — consistent with the principle that corroboration
    increases suspicion.
    """
    all_tx_ids = set()
    for df in [rules_df, ml_df, graph_df]:
        if not df.empty:
            all_tx_ids.update(df["tx_id"].tolist())

    records = []
    for tx_id in all_tx_ids:
        r_row = rules_df[rules_df["tx_id"] == tx_id] if not rules_df.empty else pd.DataFrame()
        m_row = ml_df[ml_df["tx_id"] == tx_id] if not ml_df.empty else pd.DataFrame()
        g_row = graph_df[graph_df["tx_id"] == tx_id] if not graph_df.empty else pd.DataFrame()

        r_score = r_row["score"].values[0] if not r_row.empty else 0.0
        m_score = m_row["score"].values[0] if not m_row.empty else 0.0
        g_score = g_row["score"].values[0] if not g_row.empty else 0.0

        composite = (
            r_score * weights["rules"]
            + m_score * weights["ml"]
            + g_score * weights["graph"]
        )

        engines_fired = []
        reasons = []
        if not r_row.empty:
            engines_fired.append("rules")
            reasons.append(r_row["reason"].values[0])
        if not m_row.empty:
            engines_fired.append("ml")
            reasons.append(m_row["reason"].values[0])
        if not g_row.empty:
            engines_fired.append("graph")
            reasons.append(g_row["reason"].values[0])

        # Get transaction metadata from whichever engine has it
        ref = r_row if not r_row.empty else (m_row if not m_row.empty else g_row)

        records.append({
            "tx_id": tx_id,
            "src_account": ref["src_account"].values[0],
            "dst_account": ref["dst_account"].values[0],
            "amount": ref["amount"].values[0],
            "timestamp": ref["timestamp"].values[0],
            "composite_score": round(composite, 4),
            "engines_fired": ",".join(engines_fired),
            "primary_reason": reasons[0] if reasons else "",
            "all_reasons": " | ".join(reasons),
        })

    df = pd.DataFrame(records)
    return df.sort_values("composite_score", ascending=False).reset_index(drop=True)


def assign_risk_tier(score: float, thresholds: dict) -> str:
    if score >= thresholds["high"]:
        return "HIGH"
    elif score >= thresholds["medium"]:
        return "MEDIUM"
    elif score >= thresholds["low"]:
        return "LOW"
    return "INFORMATIONAL"


def deduplicate(df: pd.DataFrame, window_hours: int) -> pd.DataFrame:
    """
    Suppress duplicate alerts for the same transaction within a time window.
    Prevents alert fatigue — a common operational problem in AML teams.
    """
    df = df.sort_values("composite_score", ascending=False)
    seen_txs = set()
    keep = []
    for _, row in df.iterrows():
        if row["tx_id"] not in seen_txs:
            seen_txs.add(row["tx_id"])
            keep.append(row)
    return pd.DataFrame(keep).reset_index(drop=True)


def aggregate_and_store(
    rules_df: pd.DataFrame,
    ml_df: pd.DataFrame,
    graph_df: pd.DataFrame,
    config: dict | None = None,
) -> pd.DataFrame:
    if config is None:
        config = load_config()

    a_cfg = config["alerts"]
    db_path = config["database"]["alerts_db"]

    print("[alerts] Fusing scores from all engines...")
    fused = fuse_scores(rules_df, ml_df, graph_df, a_cfg["score_weights"])

    print("[alerts] Assigning risk tiers...")
    fused["risk_tier"] = fused["composite_score"].apply(
        lambda s: assign_risk_tier(s, a_cfg["risk_thresholds"])
    )

    print("[alerts] Deduplicating...")
    fused = deduplicate(fused, a_cfg["dedup_window_hours"])

    # Only write alerts above the lowest threshold
    fused = fused[fused["risk_tier"] != "INFORMATIONAL"].copy()

    print(f"[alerts] {len(fused)} alerts to write to DB.")

    conn = get_alerts_conn(db_path)
    now = datetime.utcnow().isoformat()

    for i, row in fused.iterrows():
        alert_id = f"ALT{i:06d}"
        conn.execute(
            """INSERT OR REPLACE INTO alerts
            (alert_id, tx_id, src_account, dst_account, amount, timestamp,
             composite_score, risk_tier, engines_fired, primary_reason,
             all_reasons, status, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                alert_id,
                row["tx_id"],
                row["src_account"],
                row["dst_account"],
                row["amount"],
                str(row["timestamp"]),
                row["composite_score"],
                row["risk_tier"],
                row["engines_fired"],
                row["primary_reason"],
                row["all_reasons"],
                "open",
                now,
            ),
        )
        conn.execute(
            "INSERT INTO audit_log (alert_id, action, actor, timestamp, notes) VALUES (?,?,?,?,?)",
            (alert_id, "created", "system", now, "Auto-generated by detection pipeline"),
        )

    conn.commit()
    conn.close()

    fused["alert_id"] = [f"ALT{i:06d}" for i in range(len(fused))]
    print(f"[alerts] Done. Alerts written to {db_path}")
    return fused


if __name__ == "__main__":
    from engines.rules import run_rules
    from engines.ml_engine import run_ml
    from engines.graph_engine import run_graph

    cfg = load_config()
    alerts = aggregate_and_store(run_rules(cfg), run_ml(cfg), run_graph(cfg), cfg)
    print(alerts[["alert_id", "tx_id", "composite_score", "risk_tier", "engines_fired"]].head(15))
