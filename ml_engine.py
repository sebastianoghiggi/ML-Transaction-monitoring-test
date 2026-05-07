"""
engines/ml_engine.py
--------------------
Machine learning anomaly detection using Isolation Forest.

How it works:
  The model learns what "normal" transaction behaviour looks like across
  multiple features simultaneously (amount, timing, frequency, counterparty
  diversity). It then assigns each transaction an anomaly score — the harder
  it is to isolate a transaction from the rest of the dataset, the more
  "normal" it is. Transactions that are easy to isolate are flagged.

Why Isolation Forest for AML:
  - Unsupervised: no labelled fraud data required
  - Scales well to large datasets
  - Resistant to the curse of dimensionality
  - Produces a continuous score, not just a binary flag
  - Detects novel patterns not covered by pre-written rules

Limitation (important for compliance framing):
  The model is a statistical tool. Its outputs should augment human review,
  not replace it. Regulators expect explainability — always pair ML scores
  with the feature values that drove them.
"""

import sqlite3
import pandas as pd
import numpy as np
import yaml
import os
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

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


def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Build features for the Isolation Forest model.
    Each feature captures a different behavioural dimension.
    """
    df = df.sort_values("timestamp").copy()

    # Time features
    df["hour_of_day"] = df["timestamp"].dt.hour
    df["day_of_week"] = df["timestamp"].dt.dayofweek

    # Rolling transaction count per source account in last 24 hours
    df = df.set_index("timestamp")
    df["transactions_last_24h"] = (
        df.groupby("src_account")["amount"]
        .transform(lambda x: x.rolling("24h", min_periods=1).count())
    )

    # Rolling total amount per source account in last 7 days
    df["amount_last_7d"] = (
        df.groupby("src_account")["amount"]
        .transform(lambda x: x.rolling("7D", min_periods=1).sum())
    )
    df = df.reset_index()

    # Counterparty diversity: how many unique destinations seen so far per account
    df = df.reset_index()
    counterparty_counts = {}
    cp_col = []
    for _, row in df.iterrows():
        acct = row["src_account"]
        dst = row["dst_account"]
        if acct not in counterparty_counts:
            counterparty_counts[acct] = set()
        counterparty_counts[acct].add(dst)
        cp_col.append(len(counterparty_counts[acct]))
    df["counterparty_count_30d"] = cp_col

    return df


def build_explanation(row: pd.Series, feature_cols: list[str]) -> str:
    """
    Produce a human-readable explanation of why the ML model flagged
    this transaction. Critical for compliance defensibility.
    """
    parts = []
    if row["amount"] > 15000:
        parts.append(f"unusually large amount (${row['amount']:,.2f})")
    if row.get("transactions_last_24h", 0) > 8:
        parts.append(f"high transaction frequency ({row['transactions_last_24h']:.0f} in 24h)")
    if row.get("amount_last_7d", 0) > 50000:
        parts.append(f"high 7-day volume (${row['amount_last_7d']:,.2f})")
    if row.get("counterparty_count_30d", 0) > 15:
        parts.append(f"many unique counterparties ({row['counterparty_count_30d']:.0f} in 30 days)")
    if row.get("hour_of_day", 12) in [0, 1, 2, 3, 4, 5]:
        parts.append(f"off-hours transaction (hour {row['hour_of_day']:.0f})")

    if not parts:
        parts.append("statistical outlier across multiple behavioural dimensions")

    return "ML anomaly: " + "; ".join(parts)


def run_ml(config: dict | None = None) -> pd.DataFrame:
    if config is None:
        config = load_config()

    db_path = config["database"]["transactions_db"]
    ml_cfg = config["ml"]

    print("[ml] Loading and engineering features...")
    df = load_transactions(db_path)
    df = engineer_features(df)

    feature_cols = ml_cfg["features"]

    # Drop rows with NaN features (can arise from rolling windows)
    df_model = df.dropna(subset=feature_cols).copy()

    print(f"[ml] Training Isolation Forest on {len(df_model)} transactions...")
    X = df_model[feature_cols].values
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)

    model = IsolationForest(
        n_estimators=ml_cfg["n_estimators"],
        contamination=ml_cfg["contamination"],
        random_state=42,
        n_jobs=-1,
    )
    model.fit(X_scaled)

    # Raw scores: more negative = more anomalous
    raw_scores = model.score_samples(X_scaled)
    predictions = model.predict(X_scaled)  # -1 = anomaly, 1 = normal

    # Normalise to [0, 1] — higher means more anomalous
    min_s, max_s = raw_scores.min(), raw_scores.max()
    normalised = 1 - (raw_scores - min_s) / (max_s - min_s)

    df_model = df_model.copy()
    df_model["ml_score_raw"] = raw_scores
    df_model["score"] = normalised.round(4)
    df_model["is_anomaly"] = predictions == -1

    anomalies = df_model[df_model["is_anomaly"]].copy()

    anomalies["reason"] = anomalies.apply(
        lambda row: build_explanation(row, feature_cols), axis=1
    )
    anomalies["engine"] = "ml"

    result = anomalies[[
        "tx_id", "src_account", "dst_account", "amount",
        "timestamp", "score", "reason", "engine"
    ]].copy()

    print(f"[ml] {len(result)} anomalies detected.")
    return result


if __name__ == "__main__":
    results = run_ml()
    print(results[["tx_id", "score", "reason"]].head(10))
