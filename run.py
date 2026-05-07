"""
run.py
------
Single entry point for the AML Transaction Monitoring System.

Usage:
    python run.py              # Full pipeline: generate data + run engines + store alerts
    python run.py --skip-data  # Skip data generation (use existing DB)

Then open the dashboard with:
    streamlit run dashboard/app.py
"""

import argparse
import sys
import os

# Ensure the project root is always on the path, regardless of
# where Python was launched from (fixes Windows / OneDrive path issues)
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)


def main():
    parser = argparse.ArgumentParser(description="AML Transaction Monitoring Pipeline")
    parser.add_argument("--skip-data", action="store_true", help="Skip synthetic data generation")
    parser.add_argument("--dashboard", action="store_true", help="Launch dashboard after pipeline")
    args = parser.parse_args()

    print("=" * 60)
    print("  AML Transaction Monitoring System")
    print("  Demo Financial Institution")
    print("=" * 60)

    # Step 1: Generate data
    if not args.skip_data:
        print("\n[Step 1/4] Generating synthetic transaction data...")
        from data.generator import generate_all
        generate_all()
    else:
        print("\n[Step 1/4] Skipping data generation (--skip-data flag set).")

    # Step 2: Run detection engines
    print("\n[Step 2/4] Running detection engines...")

    from engines.rules import run_rules
    from engines.ml_engine import run_ml
    from engines.graph_engine import run_graph
    from data.generator import load_config

    config = load_config()

    rules_results = run_rules(config)
    ml_results = run_ml(config)
    graph_results = run_graph(config)

    # Step 3: Aggregate and store alerts
    print("\n[Step 3/4] Aggregating scores and writing alerts...")
    from alerts.aggregator import aggregate_and_store
    alerts = aggregate_and_store(rules_results, ml_results, graph_results, config)

    # Step 4: Summary
    print("\n[Step 4/4] Pipeline complete.")
    print("=" * 60)
    print(f"  Total alerts generated : {len(alerts)}")
    if not alerts.empty and "risk_tier" in alerts.columns:
        for tier in ["HIGH", "MEDIUM", "LOW"]:
            count = len(alerts[alerts["risk_tier"] == tier])
            print(f"  {tier:<10} alerts     : {count}")
    print(f"\n  Alerts database : {config['database']['alerts_db']}")
    print(f"\n  To launch the dashboard:")
    print("    streamlit run dashboard/app.py")
    print("=" * 60)

    if args.dashboard:
        print("\nLaunching dashboard...")
        os.system("streamlit run dashboard/app.py")


if __name__ == "__main__":
    main()
