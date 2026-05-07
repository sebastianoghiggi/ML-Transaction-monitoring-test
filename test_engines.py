"""
tests/test_engines.py
---------------------
Unit tests for the AML detection engines and alert aggregator.
Run with: pytest tests/
"""

import pytest
import pandas as pd
import sys
import os
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ---------------------------------------------------------------------------
# Rule engine tests
# ---------------------------------------------------------------------------

class TestRuleEngine:
    def make_tx(self, tx_id, src, dst, amount, ts=None):
        return {
            "tx_id": tx_id,
            "src_account": src,
            "dst_account": dst,
            "amount": amount,
            "currency": "USD",
            "tx_type": "transfer",
            "timestamp": ts or datetime(2024, 6, 15, 10, 0, 0),
            "description": "Test",
            "is_flagged": 0,
        }

    def test_large_cash_flags_above_threshold(self):
        from engines.rules import rule_large_cash
        df = pd.DataFrame([
            self.make_tx("TX001", "ACC001", "ACC002", 15000),
            self.make_tx("TX002", "ACC003", "ACC004", 5000),
        ])
        result = rule_large_cash(df, threshold=10000)
        assert len(result) == 1
        assert result.iloc[0]["tx_id"] == "TX001"
        assert result.iloc[0]["score"] > 0

    def test_large_cash_no_flag_below_threshold(self):
        from engines.rules import rule_large_cash
        df = pd.DataFrame([self.make_tx("TX001", "ACC001", "ACC002", 9999)])
        result = rule_large_cash(df, threshold=10000)
        assert len(result) == 0

    def test_structuring_detects_pattern(self):
        from engines.rules import rule_structuring
        base = datetime(2024, 6, 1, 9, 0, 0)
        txs = [
            self.make_tx(f"TX{i:03d}", f"ACC{i:03d}", "ACCHUB", 9200 + i * 10,
                         ts=base + timedelta(hours=i * 6))
            for i in range(5)
        ]
        df = pd.DataFrame(txs)
        result = rule_structuring(df, band_low=8000, band_high=9999, window_days=3, min_count=3)
        assert len(result) > 0
        assert all(8000 <= a <= 9999 for a in result["amount"])

    def test_velocity_flags_high_frequency(self):
        from engines.rules import rule_velocity
        base = datetime(2024, 6, 1, 9, 0, 0)
        txs = [
            self.make_tx(f"TX{i:03d}", "ACCSPAM", f"ACC{i:03d}", 1000,
                         ts=base + timedelta(hours=i))
            for i in range(12)
        ]
        df = pd.DataFrame(txs)
        result = rule_velocity(df, window_hours=24, max_count=10, max_amount=50000)
        assert len(result) > 0

    def test_score_bounded_between_0_and_1(self):
        from engines.rules import rule_large_cash
        df = pd.DataFrame([self.make_tx("TX001", "ACC001", "ACC002", 9999999)])
        result = rule_large_cash(df, threshold=10000)
        assert all(0.0 <= s <= 1.0 for s in result["score"])


# ---------------------------------------------------------------------------
# ML engine tests
# ---------------------------------------------------------------------------

class TestMLEngine:
    def test_ml_returns_dataframe_with_scores(self):
        """Smoke test: ML engine returns a valid DataFrame."""
        from engines.ml_engine import engineer_features
        import numpy as np

        base = datetime(2024, 1, 1)
        records = []
        for i in range(100):
            records.append({
                "tx_id": f"TX{i:04d}",
                "src_account": f"ACC{i % 10:03d}",
                "dst_account": f"ACC{(i+1) % 10:03d}",
                "amount": abs(float(np.random.lognormal(7, 1))),
                "currency": "USD",
                "tx_type": "transfer",
                "timestamp": base + timedelta(hours=i * 3),
                "description": "Test",
                "is_flagged": 0,
            })
        df = pd.DataFrame(records)
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        featured = engineer_features(df)
        assert "hour_of_day" in featured.columns
        assert "transactions_last_24h" in featured.columns


# ---------------------------------------------------------------------------
# Graph engine tests
# ---------------------------------------------------------------------------

class TestGraphEngine:
    def make_df(self):
        return pd.DataFrame([
            {"tx_id": "TX001", "src_account": "A", "dst_account": "B", "amount": 5000, "timestamp": datetime(2024,1,1)},
            {"tx_id": "TX002", "src_account": "B", "dst_account": "C", "amount": 4800, "timestamp": datetime(2024,1,2)},
            {"tx_id": "TX003", "src_account": "C", "dst_account": "A", "amount": 4600, "timestamp": datetime(2024,1,3)},
        ])

    def test_circular_flow_detection(self):
        from engines.graph_engine import build_graph, detect_circular_flows
        df = self.make_df()
        G = build_graph(df)
        result = detect_circular_flows(G, df, max_hops=4)
        # A→B→C→A forms a 3-node SCC
        assert len(result) > 0, "Should detect SCC containing A→B→C→A"

    def test_hub_detection(self):
        from engines.graph_engine import build_graph, detect_hubs
        txs = [
            {"tx_id": f"TX{i:03d}", "src_account": f"SPOKE{i}", "dst_account": "HUB",
             "amount": 1000, "timestamp": datetime(2024, 1, 1)}
            for i in range(8)
        ]
        df = pd.DataFrame(txs)
        G = build_graph(df)
        result = detect_hubs(G, df, min_degree=5)
        assert len(result) > 0
        assert any("HUB" in str(r) for r in result["src_account"].tolist())

    def test_passthrough_detection(self):
        from engines.graph_engine import build_graph, detect_passthroughs
        txs = [
            {"tx_id": "TX001", "src_account": "SOURCE", "dst_account": "SHELL", "amount": 50000, "timestamp": datetime(2024,1,1)},
            {"tx_id": "TX002", "src_account": "SHELL", "dst_account": "DEST", "amount": 49500, "timestamp": datetime(2024,1,2)},
        ]
        df = pd.DataFrame(txs)
        G = build_graph(df)
        result = detect_passthroughs(G, df, retention_rate=0.10)
        assert len(result) > 0, "SHELL should be flagged as pass-through"


# ---------------------------------------------------------------------------
# Aggregator tests
# ---------------------------------------------------------------------------

class TestAggregator:
    def test_score_fusion_weighted_average(self):
        from alerts.aggregator import fuse_scores
        rules_df = pd.DataFrame([{
            "tx_id": "TX001", "src_account": "A", "dst_account": "B",
            "amount": 10000, "timestamp": datetime(2024,1,1),
            "score": 0.8, "reason": "Large cash", "engine": "rules"
        }])
        ml_df = pd.DataFrame([{
            "tx_id": "TX001", "src_account": "A", "dst_account": "B",
            "amount": 10000, "timestamp": datetime(2024,1,1),
            "score": 0.6, "reason": "ML anomaly", "engine": "ml"
        }])
        graph_df = pd.DataFrame()
        weights = {"rules": 0.40, "ml": 0.35, "graph": 0.25}
        result = fuse_scores(rules_df, ml_df, graph_df, weights)
        assert len(result) == 1
        expected = 0.8 * 0.40 + 0.6 * 0.35 + 0.0 * 0.25
        assert abs(result.iloc[0]["composite_score"] - expected) < 0.001

    def test_risk_tier_assignment(self):
        from alerts.aggregator import assign_risk_tier
        thresholds = {"low": 0.30, "medium": 0.55, "high": 0.75}
        assert assign_risk_tier(0.90, thresholds) == "HIGH"
        assert assign_risk_tier(0.65, thresholds) == "MEDIUM"
        assert assign_risk_tier(0.40, thresholds) == "LOW"
        assert assign_risk_tier(0.10, thresholds) == "INFORMATIONAL"
