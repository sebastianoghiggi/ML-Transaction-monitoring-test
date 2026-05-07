"""
engines/rules.py
----------------
Rule-based detection engine. Each rule maps directly to a known AML typology
and produces a normalised risk score between 0.0 and 1.0.

Rules implemented:
  1. Large cash transaction     — single transaction >= reporting threshold
  2. Structuring (smurfing)     — multiple sub-threshold transactions in window
  3. Velocity breach            — too many / too much volume in 24 hours
  4. Dormant account spike      — sudden activity after long inactivity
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


def load_transactions(db_path: str) -> pd.DataFrame:
    conn = sqlite3.connect(db_path)
    df = pd.read_sql_query("SELECT * FROM transactions", conn)
    conn.close()
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    return df


# ---------------------------------------------------------------------------
# Individual rules — each returns a DataFrame with [tx_id, score, reason]
# ---------------------------------------------------------------------------

def rule_large_cash(df: pd.DataFrame, threshold: float) -> pd.DataFrame:
    """
    FATF Red Flag: Single cash transaction at or above the CTR threshold.
    Simple but important — forms the backbone of most CTR regimes.
    """
    hits = df[df["amount"] >= threshold].copy()
    hits["score"] = (hits["amount"] / (threshold * 3)).clip(upper=1.0)
    hits["reason"] = hits["amount"].apply(
        lambda a: f"Large transaction: ${a:,.2f} exceeds threshold of ${threshold:,.0f}"
    )
    return hits[["tx_id", "src_account", "dst_account", "amount", "timestamp", "score", "reason"]]


def rule_structuring(
    df: pd.DataFrame,
    band_low: float,
    band_high: float,
    window_days: int,
    min_count: int,
) -> pd.DataFrame:
    """
    FATF Red Flag: Multiple transactions in the sub-threshold band within a
    short window — classic smurfing / structuring behaviour.
    Regulatory basis: 31 CFR § 1010.314 (US), POCA 2002 s.328 (UK).
    """
    band = df[(df["amount"] >= band_low) & (df["amount"] <= band_high)].copy()
    band = band.sort_values("timestamp")
    window = timedelta(days=window_days)
    results = []

    for account in band["dst_account"].unique():
        acct_txs = band[band["dst_account"] == account].sort_values("timestamp")
        for i, row in acct_txs.iterrows():
            window_txs = acct_txs[
                (acct_txs["timestamp"] >= row["timestamp"])
                & (acct_txs["timestamp"] <= row["timestamp"] + window)
            ]
            if len(window_txs) >= min_count:
                score = min(1.0, len(window_txs) / 10)
                for _, tx in window_txs.iterrows():
                    results.append({
                        "tx_id": tx["tx_id"],
                        "src_account": tx["src_account"],
                        "dst_account": tx["dst_account"],
                        "amount": tx["amount"],
                        "timestamp": tx["timestamp"],
                        "score": score,
                        "reason": (
                            f"Structuring: {len(window_txs)} transactions between "
                            f"${band_low:,.0f}–${band_high:,.0f} within {window_days} days "
                            f"into account {account}"
                        ),
                    })

    if not results:
        return pd.DataFrame(columns=["tx_id", "src_account", "dst_account", "amount", "timestamp", "score", "reason"])
    return pd.DataFrame(results).drop_duplicates("tx_id")


def rule_velocity(
    df: pd.DataFrame,
    window_hours: int,
    max_count: int,
    max_amount: float,
) -> pd.DataFrame:
    """
    FATF Red Flag: Abnormally high transaction frequency or volume from a
    single account within a short timeframe. Indicates potential layering
    or rapid fund movement to avoid detection.
    """
    df = df.sort_values("timestamp")
    window = timedelta(hours=window_hours)
    results = []

    for account in df["src_account"].unique():
        acct_txs = df[df["src_account"] == account].sort_values("timestamp")
        for i, row in acct_txs.iterrows():
            window_txs = acct_txs[
                (acct_txs["timestamp"] >= row["timestamp"])
                & (acct_txs["timestamp"] <= row["timestamp"] + window)
            ]
            total_amount = window_txs["amount"].sum()
            count = len(window_txs)

            if count >= max_count or total_amount >= max_amount:
                score = min(1.0, max(count / max_count, total_amount / max_amount))
                results.append({
                    "tx_id": row["tx_id"],
                    "src_account": account,
                    "dst_account": row["dst_account"],
                    "amount": row["amount"],
                    "timestamp": row["timestamp"],
                    "score": round(score, 3),
                    "reason": (
                        f"Velocity breach: {count} transactions totalling "
                        f"${total_amount:,.2f} from {account} within {window_hours}h "
                        f"(limits: {max_count} txs / ${max_amount:,.0f})"
                    ),
                })
            break  # one flag per account per run to avoid explosion

    if not results:
        return pd.DataFrame(columns=["tx_id", "src_account", "dst_account", "amount", "timestamp", "score", "reason"])
    return pd.DataFrame(results).drop_duplicates("tx_id")


def rule_dormant_spike(
    df: pd.DataFrame, dormant_days: int, spike_multiplier: float
) -> pd.DataFrame:
    """
    FATF Red Flag: Account with no activity for an extended period suddenly
    receives or sends a significantly above-average transaction. Indicator of
    account takeover or third-party use of abandoned accounts.
    """
    df = df.sort_values("timestamp")
    results = []

    all_accounts = pd.concat([
        df[["src_account", "timestamp", "amount"]].rename(columns={"src_account": "account"}),
        df[["dst_account", "timestamp", "amount"]].rename(columns={"dst_account": "account"}),
    ])

    for account in all_accounts["account"].unique():
        acct = all_accounts[all_accounts["account"] == account].sort_values("timestamp")
        if len(acct) < 2:
            continue
        for idx in range(1, len(acct)):
            prev_ts = acct.iloc[idx - 1]["timestamp"]
            curr = acct.iloc[idx]
            gap = (curr["timestamp"] - prev_ts).days
            if gap >= dormant_days:
                historical_avg = acct.iloc[:idx]["amount"].mean()
                if historical_avg > 0 and curr["amount"] >= historical_avg * spike_multiplier:
                    score = min(1.0, curr["amount"] / (historical_avg * spike_multiplier * 2))
                    tx_row = df[df["tx_id"].isin(
                        all_accounts[all_accounts["account"] == account]["tx_id"]
                        if "tx_id" in all_accounts.columns else []
                    )]
                    results.append({
                        "tx_id": curr.get("tx_id", f"DORMANT_{account}"),
                        "src_account": account,
                        "dst_account": account,
                        "amount": curr["amount"],
                        "timestamp": curr["timestamp"],
                        "score": round(score, 3),
                        "reason": (
                            f"Dormant account spike: {gap} days inactive, "
                            f"then ${curr['amount']:,.2f} vs avg ${historical_avg:,.2f} "
                            f"({curr['amount']/historical_avg:.1f}x spike) on account {account}"
                        ),
                    })

    if not results:
        return pd.DataFrame(columns=["tx_id", "src_account", "dst_account", "amount", "timestamp", "score", "reason"])
    return pd.DataFrame(results).drop_duplicates("tx_id")


# ---------------------------------------------------------------------------
# Main runner
# ---------------------------------------------------------------------------

def run_rules(config: dict | None = None) -> pd.DataFrame:
    if config is None:
        config = load_config()

    db_path = config["database"]["transactions_db"]
    r = config["rules"]

    print("[rules] Loading transactions...")
    df = load_transactions(db_path)

    print("[rules] Running rule: large cash...")
    r1 = rule_large_cash(df, r["large_cash_threshold"])

    print("[rules] Running rule: structuring...")
    r2 = rule_structuring(
        df,
        r["structuring_band_low"],
        r["structuring_band_high"],
        r["structuring_window_days"],
        r["structuring_count"],
    )

    print("[rules] Running rule: velocity...")
    r3 = rule_velocity(
        df,
        r["velocity_window_hours"],
        r["velocity_max_transactions"],
        r["velocity_max_amount"],
    )

    print("[rules] Running rule: dormant spike...")
    r4 = rule_dormant_spike(df, r["dormant_days"], r["dormant_spike_multiplier"])

    combined = pd.concat([r1, r2, r3, r4], ignore_index=True)
    combined["engine"] = "rules"

    # Keep highest score per tx
    combined = (
        combined.sort_values("score", ascending=False)
        .drop_duplicates("tx_id")
        .reset_index(drop=True)
    )

    print(f"[rules] {len(combined)} rule alerts generated.")
    return combined


if __name__ == "__main__":
    results = run_rules()
    print(results[["tx_id", "score", "reason"]].head(10))
