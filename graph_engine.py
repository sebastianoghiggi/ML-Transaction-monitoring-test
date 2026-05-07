"""
engines/graph_engine.py
-----------------------
Graph-based detection engine using NetworkX.

How it works:
  Every account is a node. Every transaction is a directed edge with the
  amount as its weight. From this network we detect structural patterns
  that are invisible at the individual transaction level.

Patterns detected:
  1. Hub accounts       — nodes with unusually high in-degree or out-degree
                          (many senders or many recipients). Classic aggregation
                          point before layering.
  2. Circular flows     — cycles in the transaction graph where funds return
                          to their origin, indicating layering through a chain
                          of intermediary accounts.
  3. Pass-through nodes — accounts where nearly all inflows are immediately
                          re-transmitted, retaining almost no balance.
                          Characteristic of shell company behaviour.

Regulatory relevance:
  Graph analysis is the methodology used by financial intelligence units and
  specialist AML platforms (e.g. Quantexa, BAE NetReveal) to map networks of
  related entities. The FATF Guidance on Beneficial Ownership (2023) and the
  EU's AMLD6 both emphasise the importance of network-level analysis to detect
  layering and integration-phase laundering.
"""

import sqlite3
import pandas as pd
import networkx as nx
import yaml
import os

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


def build_graph(df: pd.DataFrame) -> nx.DiGraph:
    """Build a directed weighted transaction graph from the dataset."""
    G = nx.DiGraph()
    for _, row in df.iterrows():
        src, dst, amt = row["src_account"], row["dst_account"], row["amount"]
        if G.has_edge(src, dst):
            G[src][dst]["weight"] += amt
            G[src][dst]["count"] += 1
            G[src][dst]["tx_ids"].append(row["tx_id"])
        else:
            G.add_edge(src, dst, weight=amt, count=1, tx_ids=[row["tx_id"]])
    return G


def detect_hubs(
    G: nx.DiGraph, df: pd.DataFrame, min_degree: int
) -> pd.DataFrame:
    """
    Flag accounts with high in-degree (many senders) or out-degree (many
    recipients). High in-degree hubs are aggregation points; high out-degree
    hubs disperse funds after layering.
    """
    results = []
    for node in G.nodes():
        in_deg = G.in_degree(node)
        out_deg = G.out_degree(node)
        if in_deg >= min_degree or out_deg >= min_degree:
            # Take the most recent transaction touching this hub
            node_txs = df[
                (df["src_account"] == node) | (df["dst_account"] == node)
            ].sort_values("timestamp", ascending=False)
            if node_txs.empty:
                continue
            latest = node_txs.iloc[0]
            total_in = df[df["dst_account"] == node]["amount"].sum()
            total_out = df[df["src_account"] == node]["amount"].sum()
            score = min(1.0, max(in_deg, out_deg) / (min_degree * 3))
            results.append({
                "tx_id": latest["tx_id"],
                "src_account": node,
                "dst_account": latest["dst_account"],
                "amount": latest["amount"],
                "timestamp": latest["timestamp"],
                "score": round(score, 3),
                "reason": (
                    f"Hub account: {node} has in-degree {in_deg}, out-degree {out_deg}. "
                    f"Total inflow ${total_in:,.2f}, outflow ${total_out:,.2f}."
                ),
            })

    if not results:
        return pd.DataFrame(columns=["tx_id", "src_account", "dst_account", "amount", "timestamp", "score", "reason"])
    return pd.DataFrame(results)


def detect_circular_flows(
    G: nx.DiGraph, df: pd.DataFrame, max_hops: int
) -> pd.DataFrame:
    """
    Detect circular fund flows using Strongly Connected Components (SCCs).
    A SCC with more than one node means there is a cycle — funds can return
    to their origin. This is memory-safe on large graphs unlike full
    simple_cycles enumeration.

    FATF Typology: Layering via circular transactions.
    """
    results = []
    try:
        sccs = [scc for scc in nx.strongly_connected_components(G) if len(scc) > 1]
    except Exception:
        return pd.DataFrame(columns=["tx_id", "src_account", "dst_account", "amount", "timestamp", "score", "reason"])

    for scc in sccs[:50]:  # cap at 50 SCCs to avoid runaway
        scc_list = list(scc)
        if len(scc_list) > max_hops:
            continue
        # Find any transaction originating from within this SCC
        scc_txs = df[
            df["src_account"].isin(scc_list) & df["dst_account"].isin(scc_list)
        ].sort_values("timestamp")
        if scc_txs.empty:
            continue
        tx = scc_txs.iloc[0]
        score = min(1.0, 0.5 + (len(scc_list) / max_hops) * 0.5)
        results.append({
            "tx_id": tx["tx_id"],
            "src_account": tx["src_account"],
            "dst_account": tx["dst_account"],
            "amount": tx["amount"],
            "timestamp": tx["timestamp"],
            "score": round(score, 3),
            "reason": (
                f"Circular flow detected: {len(scc_list)}-account strongly connected component "
                f"(accounts: {', '.join(scc_list[:4])}{'...' if len(scc_list) > 4 else ''}). "
                f"Funds can cycle back to origin — classic layering pattern."
            ),
        })

    if not results:
        return pd.DataFrame(columns=["tx_id", "src_account", "dst_account", "amount", "timestamp", "score", "reason"])
    return pd.DataFrame(results).drop_duplicates("tx_id")


def detect_passthroughs(
    G: nx.DiGraph, df: pd.DataFrame, retention_rate: float
) -> pd.DataFrame:
    """
    Detect accounts that act as pass-throughs: nearly all inflows are
    immediately re-transmitted with little or no net retention. This
    is characteristic of shell companies used in layering schemes.
    """
    results = []
    for node in G.nodes():
        total_in = df[df["dst_account"] == node]["amount"].sum()
        total_out = df[df["src_account"] == node]["amount"].sum()
        if total_in == 0:
            continue
        retained = (total_in - total_out) / total_in
        if total_in > 5000 and retained < retention_rate:
            node_txs = df[
                (df["src_account"] == node) | (df["dst_account"] == node)
            ].sort_values("timestamp", ascending=False)
            if node_txs.empty:
                continue
            latest = node_txs.iloc[0]
            score = min(1.0, (1 - retained) * 0.9)
            results.append({
                "tx_id": latest["tx_id"],
                "src_account": node,
                "dst_account": latest["dst_account"],
                "amount": latest["amount"],
                "timestamp": latest["timestamp"],
                "score": round(score, 3),
                "reason": (
                    f"Pass-through account: {node} retained only "
                    f"{retained*100:.1f}% of ${total_in:,.2f} inflow "
                    f"(threshold: {retention_rate*100:.0f}%). Potential shell account."
                ),
            })

    if not results:
        return pd.DataFrame(columns=["tx_id", "src_account", "dst_account", "amount", "timestamp", "score", "reason"])
    return pd.DataFrame(results)


def run_graph(config: dict | None = None) -> pd.DataFrame:
    if config is None:
        config = load_config()

    db_path = config["database"]["transactions_db"]
    g_cfg = config["graph"]

    print("[graph] Loading transactions and building network graph...")
    df = load_transactions(db_path)
    G = build_graph(df)
    print(f"[graph] Graph built: {G.number_of_nodes()} nodes, {G.number_of_edges()} edges.")

    print("[graph] Detecting hub accounts...")
    hubs = detect_hubs(G, df, g_cfg["min_hub_degree"])

    print("[graph] Detecting circular flows (layering cycles)...")
    cycles = detect_circular_flows(G, df, g_cfg["circular_flow_max_hops"])

    print("[graph] Detecting pass-through accounts...")
    passthroughs = detect_passthroughs(G, df, g_cfg["passthrough_retention_rate"])

    combined = pd.concat([hubs, cycles, passthroughs], ignore_index=True)
    combined["engine"] = "graph"

    combined = (
        combined.sort_values("score", ascending=False)
        .drop_duplicates("tx_id")
        .reset_index(drop=True)
    )

    print(f"[graph] {len(combined)} graph alerts generated.")
    return combined


if __name__ == "__main__":
    results = run_graph()
    print(results[["tx_id", "score", "reason"]].head(10))
