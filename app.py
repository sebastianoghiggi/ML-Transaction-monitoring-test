import sys, os
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.chdir(HERE)

import streamlit as st
import sqlite3
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import networkx as nx
import yaml

from sar_generator import generate_sar_narrative

def load_cfg():
    with open(os.path.join(HERE, "settings.yaml")) as f:
        cfg = yaml.safe_load(f)
    cfg["database"]["transactions_db"] = os.path.join(HERE, "transactions.db")
    cfg["database"]["alerts_db"] = os.path.join(HERE, "alerts.db")
    return cfg

cfg = load_cfg()
alerts_db = cfg["database"]["alerts_db"]
tx_db = cfg["database"]["transactions_db"]

st.set_page_config(page_title="AML Monitor", page_icon="AML", layout="wide")

@st.cache_data(ttl=60)
def load_alerts(db_path):
    if not os.path.exists(db_path):
        return pd.DataFrame()
    conn = sqlite3.connect(db_path)
    df = pd.read_sql_query("SELECT * FROM alerts ORDER BY composite_score DESC", conn)
    conn.close()
    if not df.empty:
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df["created_at"] = pd.to_datetime(df["created_at"])
    return df

@st.cache_data(ttl=60)
def load_transactions(db_path):
    if not os.path.exists(db_path):
        return pd.DataFrame()
    conn = sqlite3.connect(db_path)
    df = pd.read_sql_query("SELECT * FROM transactions ORDER BY timestamp", conn)
    conn.close()
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    return df

def tier_color(tier):
    return {"HIGH": "#E24B4A", "MEDIUM": "#EF9F27", "LOW": "#639922"}.get(tier, "#888")

alerts = load_alerts(alerts_db)
txs = load_transactions(tx_db)

st.sidebar.title("AML Monitor")
st.sidebar.markdown("---")
page = st.sidebar.radio("Navigate", [
    "Overview",
    "Alert Queue",
    "Transaction Drilldown",
    "Graph Explorer",
    "SAR Generator"
])
st.sidebar.markdown("---")
st.sidebar.caption("Demo Financial Institution\nAML Monitoring System v1.0")

# ── PAGE 1: Overview ──────────────────────────────────────────────────────────
if page == "Overview":
    st.title("AML Dashboard — Overview")
    st.markdown("Real-time summary of transaction monitoring activity across all detection engines.")

    if alerts.empty:
        st.warning("No alerts found. Run start_aml_monitor.bat to generate data.")
        st.stop()

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total Alerts", len(alerts))
    c2.metric("HIGH Risk", len(alerts[alerts["risk_tier"] == "HIGH"]))
    c3.metric("MEDIUM Risk", len(alerts[alerts["risk_tier"] == "MEDIUM"]))
    c4.metric("Open Cases", len(alerts[alerts["status"] == "open"]))
    c5.metric("Total Flagged ($)", f"${alerts['amount'].sum():,.0f}")

    st.markdown("---")
    col_a, col_b = st.columns(2)

    with col_a:
        st.subheader("Alerts by Risk Tier")
        tier_counts = alerts["risk_tier"].value_counts().reset_index()
        tier_counts.columns = ["Risk Tier", "Count"]
        fig = px.bar(
            tier_counts, x="Risk Tier", y="Count",
            color="Risk Tier",
            color_discrete_map={"HIGH": "#E24B4A", "MEDIUM": "#EF9F27", "LOW": "#639922"},
            template="plotly_white"
        )
        fig.update_layout(showlegend=False, height=300)
        st.plotly_chart(fig, use_container_width=True)

    with col_b:
        st.subheader("Detection Engine Coverage")
        engine_counts = (
            alerts["engines_fired"]
            .str.split(",")
            .explode()
            .str.strip()
            .value_counts()
            .reset_index()
        )
        engine_counts.columns = ["Engine", "Alerts"]
        fig2 = px.pie(
            engine_counts, names="Engine", values="Alerts",
            color_discrete_sequence=["#534AB7", "#1D9E75", "#D85A30"],
            template="plotly_white", hole=0.4
        )
        fig2.update_layout(height=300)
        st.plotly_chart(fig2, use_container_width=True)

    st.subheader("Alert Volume Over Time")
    ts_df = alerts.copy()
    ts_df["date"] = ts_df["timestamp"].dt.date
    ts_agg = ts_df.groupby(["date", "risk_tier"]).size().reset_index(name="count")
    fig3 = px.area(
        ts_agg, x="date", y="count", color="risk_tier",
        color_discrete_map={"HIGH": "#E24B4A", "MEDIUM": "#EF9F27", "LOW": "#639922"},
        template="plotly_white",
        labels={"count": "Number of Alerts", "date": "Date", "risk_tier": "Risk Tier"}
    )
    fig3.update_layout(height=280)
    st.plotly_chart(fig3, use_container_width=True)

    st.subheader("Risk Score Distribution")
    fig4 = px.histogram(
        alerts, x="composite_score", nbins=30, template="plotly_white",
        color_discrete_sequence=["#534AB7"],
        labels={"composite_score": "Composite Risk Score"}
    )
    fig4.update_layout(height=250)
    st.plotly_chart(fig4, use_container_width=True)

# ── PAGE 2: Alert Queue ───────────────────────────────────────────────────────
elif page == "Alert Queue":
    st.title("Alert Queue")
    st.markdown(
        "This is the primary working view for an AML analyst. "
        "Every transaction flagged by one or more detection engines appears here, "
        "ranked by composite risk score. Use the filters to triage by tier, engine, or status."
    )

    if alerts.empty:
        st.warning("No alerts found. Run the pipeline first.")
        st.stop()

    c1, c2, c3 = st.columns(3)
    tier_filter   = c1.multiselect("Risk Tier", ["HIGH", "MEDIUM", "LOW"], default=["HIGH", "MEDIUM", "LOW"])
    engine_filter = c2.multiselect("Engine", ["rules", "ml", "graph"], default=["rules", "ml", "graph"])
    status_filter = c3.multiselect("Status", ["open", "closed", "escalated"], default=["open"])

    filtered = alerts[
        alerts["risk_tier"].isin(tier_filter) &
        alerts["status"].isin(status_filter) &
        alerts["engines_fired"].apply(lambda e: any(eng in e for eng in engine_filter))
    ].copy()

    st.markdown(f"**{len(filtered)} alerts** match your filters.")
    display_cols = ["alert_id", "tx_id", "amount", "risk_tier", "composite_score",
                    "engines_fired", "primary_reason", "status"]
    st.dataframe(filtered[[c for c in display_cols if c in filtered.columns]],
                 use_container_width=True, height=400)

    st.markdown("---")
    st.subheader("Alert Detail")
    if not filtered.empty:
        selected_id = st.selectbox("Select alert to inspect", filtered["alert_id"].tolist())
        row = filtered[filtered["alert_id"] == selected_id].iloc[0]
        c1, c2, c3 = st.columns(3)
        c1.metric("Amount", f"${row['amount']:,.2f}")
        c2.metric("Score", f"{row['composite_score']:.3f}")
        c3.metric("Risk Tier", row["risk_tier"])
        st.markdown(f"**Engines fired:** `{row['engines_fired']}`")
        st.markdown("**Detection reasons:**")
        for reason in str(row["all_reasons"]).split(" | "):
            st.info(reason)

# ── PAGE 3: Transaction Drilldown ─────────────────────────────────────────────
elif page == "Transaction Drilldown":
    st.title("Transaction Drilldown")
    st.markdown(
        "Search for a specific account or transaction to see its full history. "
        "This mirrors the investigation view an analyst would use after picking up "
        "an alert from the queue — drilling into the underlying activity to build "
        "the factual picture before deciding whether to file a SAR."
    )

    if txs.empty:
        st.warning("No transaction data found.")
        st.stop()

    search = st.text_input("Search by Account ID or Transaction ID", placeholder="e.g. ACC00042")
    result = txs[
        txs["tx_id"].str.contains(search, case=False) |
        txs["src_account"].str.contains(search, case=False) |
        txs["dst_account"].str.contains(search, case=False)
    ] if search else txs.head(200)

    st.markdown(f"Showing **{len(result)}** transactions.")
    st.dataframe(result, use_container_width=True, height=350)

    if search and not result.empty:
        account_txs = txs[
            (txs["src_account"] == search) | (txs["dst_account"] == search)
        ].sort_values("timestamp")
        if not account_txs.empty:
            fig = px.scatter(
                account_txs, x="timestamp", y="amount", color="tx_type",
                hover_data=["tx_id", "src_account", "dst_account"],
                template="plotly_white",
                labels={"amount": "Amount (USD)", "timestamp": "Date"}
            )
            fig.update_layout(height=350)
            st.plotly_chart(fig, use_container_width=True)
            flagged = account_txs[account_txs["is_flagged"] == 1]
            if not flagged.empty:
                st.error(f"{len(flagged)} flagged transactions detected for this account.")
                st.dataframe(
                    flagged[["tx_id", "timestamp", "amount", "tx_type", "description"]],
                    use_container_width=True
                )

# ── PAGE 4: Graph Explorer ────────────────────────────────────────────────────
elif page == "Graph Explorer":
    st.title("Graph Explorer")
    st.markdown(
        "Each node is a bank account. Lines show transaction relationships. "
        "Node size reflects total transaction volume — larger means more money moved. "
        "Red nodes have active alerts. "
        "**Hover over any node** to see inflow/outflow details. "
        "Look for: one large red node with many connections (hub), "
        "a tight cluster of red nodes (circular flow), "
        "or a chain of nodes each connected to exactly two others (pass-through)."
    )

    if txs.empty:
        st.warning("No transaction data found.")
        st.stop()

    col1, col2 = st.columns([3, 1])
    with col1:
        max_nodes = st.slider("Max accounts to display", 20, 120, 50)
    with col2:
        show_labels = st.checkbox("Show account labels", value=False)

    top_accounts = pd.concat([
        txs["src_account"].value_counts(),
        txs["dst_account"].value_counts()
    ]).groupby(level=0).sum().nlargest(max_nodes).index.tolist()

    sub_txs = txs[
        txs["src_account"].isin(top_accounts) &
        txs["dst_account"].isin(top_accounts)
    ].head(800)

    G = nx.DiGraph()
    for _, row in sub_txs.iterrows():
        if G.has_edge(row["src_account"], row["dst_account"]):
            G[row["src_account"]][row["dst_account"]]["weight"] += row["amount"]
            G[row["src_account"]][row["dst_account"]]["count"]  += 1
        else:
            G.add_edge(row["src_account"], row["dst_account"],
                       weight=row["amount"], count=1)

    flagged_accounts = (
        set(alerts["src_account"].tolist() + alerts["dst_account"].tolist())
        if not alerts.empty else set()
    )

    pos = nx.spring_layout(G, seed=42, k=0.9)

    # Plain lines — no arrows, no lag
    edge_x, edge_y = [], []
    for src, dst in G.edges():
        x0, y0 = pos[src]
        x1, y1 = pos[dst]
        edge_x += [x0, x1, None]
        edge_y += [y0, y1, None]

    edge_trace = go.Scatter(
        x=edge_x, y=edge_y,
        mode="lines",
        line=dict(width=0.4, color="rgba(140,140,140,0.4)"),
        hoverinfo="none",
    )

    # Node sizes by total dollar volume
    volume = {}
    for n in G.nodes():
        out_vol = sum(G[n][nb]["weight"] for nb in G.successors(n))
        in_vol  = sum(G[nb][n]["weight"] for nb in G.predecessors(n))
        volume[n] = out_vol + in_vol
    max_vol = max(volume.values()) if volume else 1
    node_sizes = [10 + 28 * (volume[n] / max_vol) for n in G.nodes()]

    node_colors = [
        "#E24B4A" if n in flagged_accounts else "#534AB7"
        for n in G.nodes()
    ]

    hover_texts = []
    for n in G.nodes():
        in_deg  = G.in_degree(n)
        out_deg = G.out_degree(n)
        in_vol  = sum(G[nb][n]["weight"] for nb in G.predecessors(n))
        out_vol = sum(G[n][nb]["weight"] for nb in G.successors(n))
        n_tx    = sum(G[nb][n].get("count",1) for nb in G.predecessors(n)) +                   sum(G[n][nb].get("count",1) for nb in G.successors(n))
        alert_flag = " — ALERTED" if n in flagged_accounts else ""
        hover_texts.append(
            f"<b>{n}</b>{alert_flag}<br>"
            f"Receives from {in_deg} accounts  ${in_vol:,.0f}<br>"
            f"Sends to {out_deg} accounts  ${out_vol:,.0f}<br>"
            f"Total transactions: {n_tx}"
        )

    node_trace = go.Scatter(
        x=[pos[n][0] for n in G.nodes()],
        y=[pos[n][1] for n in G.nodes()],
        mode="markers+text" if show_labels else "markers",
        text=list(G.nodes()) if show_labels else [],
        textposition="top center",
        textfont=dict(size=7),
        marker=dict(
            size=node_sizes,
            color=node_colors,
            opacity=0.88,
            line=dict(width=0.8, color="white"),
        ),
        hovertext=hover_texts,
        hoverinfo="text",
    )

    fig = go.Figure(
        data=[edge_trace, node_trace],
        layout=go.Layout(
            showlegend=False,
            hovermode="closest",
            height=600,
            margin=dict(b=10, l=0, r=0, t=0),
            template="plotly_white",
            xaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
            yaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        )
    )
    st.plotly_chart(fig, use_container_width=True)
    st.markdown(
        "**Red** = account with active alert. "
        "**Size** = total transaction volume. "
        "**Hover** over any node for inflow / outflow breakdown."
    )

# ── PAGE 5: SAR Generator ─────────────────────────────────────────────────────
elif page == "SAR Generator":
    st.title("SAR Draft Generator")
    st.markdown(
        "Select any HIGH or MEDIUM alert to generate a structured draft SAR narrative. "
        "The draft includes the subject account details, transaction summary, suspected "
        "typology with FATF regulatory citation, and a pre-filing checklist for the MLRO. "
        "It is intended as a starting point for the reviewing officer — not a final filing."
    )
    st.warning(
        "All drafts must be reviewed and approved by a qualified MLRO before filing. "
        "The tipping-off prohibition applies (POCA 2002 s.333A / 31 CFR 1020.320(e)). "
        "Do not discuss the subject of a potential SAR with the customer."
    )

    if alerts.empty:
        st.error("No alerts found. Run the pipeline first.")
        st.stop()

    high_alerts = alerts[alerts["risk_tier"].isin(["HIGH", "MEDIUM"])].copy()
    c1, c2 = st.columns([2, 1])
    with c1:
        selected_alert = st.selectbox(
            "Select alert",
            high_alerts["alert_id"].tolist(),
            format_func=lambda x: (
                f"{x}  —  "
                f"{high_alerts[high_alerts['alert_id']==x]['risk_tier'].values[0]}  |  "
                f"${high_alerts[high_alerts['alert_id']==x]['amount'].values[0]:,.2f}  |  "
                f"Score: {high_alerts[high_alerts['alert_id']==x]['composite_score'].values[0]:.3f}"
            )
        )
    if selected_alert:
        row = alerts[alerts["alert_id"] == selected_alert].iloc[0]
        with c2:
            st.metric("Risk Tier", row["risk_tier"])
            st.metric("Score", f"{row['composite_score']:.3f}")
        if st.button("Generate Draft SAR Narrative", type="primary"):
            with st.spinner("Drafting narrative..."):
                narrative = generate_sar_narrative(selected_alert, cfg)
            st.text_area("Draft SAR Narrative", narrative, height=600)
            st.download_button(
                label="Download as .txt",
                data=narrative,
                file_name=f"SAR_draft_{selected_alert}.txt",
                mime="text/plain"
            )
