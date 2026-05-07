import sys, os

# All files are in the same flat folder
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.chdir(HERE)

# Patch the config paths to use flat structure
import yaml

CONFIG_PATH = os.path.join(HERE, "settings.yaml")

def load_config():
    with open(CONFIG_PATH) as f:
        cfg = yaml.safe_load(f)
    # Override DB paths to be flat in the same folder
    cfg["database"]["transactions_db"] = os.path.join(HERE, "transactions.db")
    cfg["database"]["alerts_db"] = os.path.join(HERE, "alerts.db")
    return cfg

config = load_config()

# Import all modules directly (they're all in the same folder)
import generator
import rules
import ml_engine
import graph_engine
import aggregator

print("=" * 60)
print("  AML Transaction Monitoring System")
print("  Demo Financial Institution")
print("=" * 60)

print("\n[Step 1/4] Generating synthetic transaction data...")
generator.generate_all(config)

print("\n[Step 2/4] Running detection engines...")
r = rules.run_rules(config)
m = ml_engine.run_ml(config)
g = graph_engine.run_graph(config)

print("\n[Step 3/4] Writing alerts...")
alerts = aggregator.aggregate_and_store(r, m, g, config)

print("\n[Step 4/4] Done.")
print("=" * 60)
print(f"  Total alerts : {len(alerts)}")
if not alerts.empty and "risk_tier" in alerts.columns:
    for tier in ["HIGH", "MEDIUM", "LOW"]:
        print(f"  {tier:<10} : {len(alerts[alerts['risk_tier'] == tier])}")
print("=" * 60)
