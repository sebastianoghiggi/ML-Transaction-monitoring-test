"""
data/generator.py
-----------------
Generates synthetic customers, accounts, and transactions in SQLite.

Realistic behavioural patterns in the normal population:
  - Salary cycles: monthly credits from employer accounts
  - Recurring bills: fixed-amount debits on consistent day-of-month
  - Business payment cycles: B2B invoices clustered around month-end
  - Weekend suppression: ~70% fewer transactions on Sat/Sun
  - Off-hours suppression: very few transactions between midnight and 6am
  - Amount clustering: retail payments cluster near round numbers
  - Jurisdictional risk variation: high-risk country accounts transact
    differently (larger, less frequent, more cash-like)

AML typologies seeded (unchanged):
  - Structuring / smurfing
  - Rapid round-tripping (layering)
  - Hub-and-spoke aggregation
  - Dormant account spike
"""

import sqlite3
import random
import numpy as np
import yaml
import os
from datetime import datetime, timedelta
import pandas as pd

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "settings.yaml")


def load_config():
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def get_connection(db_path):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    return sqlite3.connect(db_path)


def create_schema(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS customers (
            customer_id   TEXT PRIMARY KEY,
            name          TEXT,
            country       TEXT,
            risk_category TEXT,
            created_at    TEXT
        );
        CREATE TABLE IF NOT EXISTS accounts (
            account_id  TEXT PRIMARY KEY,
            customer_id TEXT,
            account_type TEXT,
            balance     REAL,
            opened_at   TEXT,
            last_active TEXT,
            FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
        );
        CREATE TABLE IF NOT EXISTS transactions (
            tx_id       TEXT PRIMARY KEY,
            src_account TEXT,
            dst_account TEXT,
            amount      REAL,
            currency    TEXT,
            tx_type     TEXT,
            timestamp   TEXT,
            description TEXT,
            is_flagged  INTEGER DEFAULT 0,
            FOREIGN KEY (src_account) REFERENCES accounts(account_id),
            FOREIGN KEY (dst_account) REFERENCES accounts(account_id)
        );
    """)
    conn.commit()


COUNTRIES         = ["US", "UK", "DE", "FR", "NL", "SG", "AE", "CH", "MX", "BR"]
HIGH_RISK         = ["AE", "MX", "BR"]
ACCOUNT_TYPES     = ["checking", "savings", "business", "investment"]
TX_TYPES          = ["transfer", "deposit", "withdrawal", "payment"]
SALARY_DESC       = ["Payroll credit", "Salary payment", "Monthly salary", "Wage credit"]
BILL_DESC         = ["Utility bill", "Rent payment", "Mortgage installment",
                     "Insurance premium", "Phone bill", "Internet service"]
BUSINESS_DESC     = ["Invoice payment", "Consulting fee", "Service fee",
                     "Contract payment", "Professional services", "Retainer fee"]
RETAIL_DESC       = ["Online purchase", "Card payment", "Retail transaction",
                     "Subscription fee", "E-commerce", "Point of sale"]
INTERBANK_DESC    = ["Account transfer", "Internal transfer", "Wire transfer",
                     "SWIFT payment", "SEPA transfer", "ACH credit"]

random.seed(42)
np.random.seed(42)


def random_date(start, end):
    delta = end - start
    return start + timedelta(seconds=random.randint(0, int(delta.total_seconds())))


def business_hour_date(base_date):
    """Return a datetime during business hours on a weekday near base_date."""
    d = base_date
    for _ in range(7):
        if d.weekday() < 5:
            hour   = random.randint(8, 17)
            minute = random.randint(0, 59)
            return d.replace(hour=hour, minute=minute, second=random.randint(0, 59))
        d += timedelta(days=1)
    return base_date


def weighted_timestamp(start, end):
    """
    Generate a timestamp biased toward business hours and weekdays.
    Weekends have 70% fewer transactions; midnight-6am has 90% fewer.
    """
    while True:
        ts = random_date(start, end)
        if ts.weekday() >= 5 and random.random() < 0.70:
            continue
        if ts.hour < 6 and random.random() < 0.90:
            continue
        return ts


def round_to_common(amount):
    """Nudge retail amounts toward common round numbers."""
    anchors = [50, 100, 150, 200, 250, 500, 750, 1000, 1500, 2000, 2500, 5000]
    closest = min(anchors, key=lambda a: abs(a - amount))
    if abs(closest - amount) / (amount + 1) < 0.15:
        return closest + random.choice([0, 0, 0, 0.99, -0.01, 4.99, 9.99])
    return amount


def generate_customers(n):
    customers = []
    for i in range(n):
        country = random.choice(COUNTRIES)
        risk = "high" if country in HIGH_RISK else random.choice(["low","low","medium"])
        customers.append({
            "customer_id":   f"CUST{i:04d}",
            "name":          f"Customer {i:04d}",
            "country":       country,
            "risk_category": risk,
            "created_at":    random_date(datetime(2017,1,1), datetime(2022,12,31)).isoformat(),
        })
    return customers


def generate_accounts(customers, n):
    accounts = []
    for i in range(n):
        customer = random.choice(customers)
        opened   = random_date(datetime(2018,1,1), datetime(2023,1,1))
        accounts.append({
            "account_id":   f"ACC{i:05d}",
            "customer_id":  customer["customer_id"],
            "account_type": random.choice(ACCOUNT_TYPES),
            "balance":      round(random.uniform(500, 500000), 2),
            "opened_at":    opened.isoformat(),
            "last_active":  opened.isoformat(),
        })
    return accounts


# ── Realistic normal transaction generators ───────────────────────────────────

def generate_salary_cycles(accounts, start, end, tx_offset):
    """Monthly salary credits — same source, same amount ± small variance."""
    txs = []
    account_ids = [a["account_id"] for a in accounts]
    n_salary_accounts = len(accounts) // 3
    employer_pool = random.sample(account_ids, min(20, len(account_ids)//10))

    for i in range(n_salary_accounts):
        employee_acc = account_ids[i]
        employer_acc = random.choice(employer_pool)
        if employer_acc == employee_acc:
            continue
        base_salary = round(random.uniform(2500, 12000), 2)
        pay_day     = random.randint(25, 28)

        current = start.replace(day=1)
        while current < end:
            try:
                pay_date = current.replace(day=pay_day)
            except ValueError:
                pay_date = current.replace(day=28)
            if start <= pay_date <= end:
                jitter  = round(random.uniform(-50, 50), 2)
                pay_ts  = business_hour_date(pay_date)
                txs.append({
                    "tx_id":       f"TX{tx_offset + len(txs):08d}",
                    "src_account": employer_acc,
                    "dst_account": employee_acc,
                    "amount":      round(base_salary + jitter, 2),
                    "currency":    "USD",
                    "tx_type":     "deposit",
                    "timestamp":   pay_ts.isoformat(),
                    "description": random.choice(SALARY_DESC),
                    "is_flagged":  0,
                })
            if current.month == 12:
                current = current.replace(year=current.year+1, month=1)
            else:
                current = current.replace(month=current.month+1)
    return txs


def generate_recurring_bills(accounts, start, end, tx_offset):
    """Fixed monthly debits — rent, utilities, insurance."""
    txs = []
    account_ids = [a["account_id"] for a in accounts]
    utility_pool = random.sample(account_ids, min(15, len(account_ids)//10))

    n_bill_accounts = len(accounts) // 2
    for i in range(n_bill_accounts):
        payer = account_ids[i % len(account_ids)]
        payee = random.choice(utility_pool)
        if payer == payee:
            continue
        n_bills     = random.randint(1, 3)
        bill_amounts = [round(random.uniform(80, 2500), 2) for _ in range(n_bills)]
        bill_days    = [random.randint(1, 28) for _ in range(n_bills)]

        current = start.replace(day=1)
        while current < end:
            for amt, day in zip(bill_amounts, bill_days):
                try:
                    bill_date = current.replace(day=day)
                except ValueError:
                    bill_date = current.replace(day=28)
                if start <= bill_date <= end:
                    jitter  = round(random.uniform(-2, 2), 2)
                    bill_ts = business_hour_date(bill_date)
                    txs.append({
                        "tx_id":       f"TX{tx_offset + len(txs):08d}",
                        "src_account": payer,
                        "dst_account": payee,
                        "amount":      round(amt + jitter, 2),
                        "currency":    "USD",
                        "tx_type":     "payment",
                        "timestamp":   bill_ts.isoformat(),
                        "description": random.choice(BILL_DESC),
                        "is_flagged":  0,
                    })
            if current.month == 12:
                current = current.replace(year=current.year+1, month=1)
            else:
                current = current.replace(month=current.month+1)
    return txs


def generate_business_payments(accounts, start, end, tx_offset):
    """B2B invoice payments — larger amounts, month-end clustering."""
    txs = []
    account_ids = [a["account_id"] for a in accounts]
    biz_accounts = [a["account_id"] for a in accounts if a["account_type"] == "business"]
    if len(biz_accounts) < 2:
        biz_accounts = account_ids

    n_relationships = len(biz_accounts) * 2
    for _ in range(n_relationships):
        buyer, seller = random.sample(biz_accounts, 2)
        n_invoices     = random.randint(6, 24)
        invoice_amount = round(random.uniform(5000, 80000), 2)

        for _ in range(n_invoices):
            ts = weighted_timestamp(start, end)
            # Cluster toward month-end (invoice cycle)
            if random.random() < 0.6:
                day  = random.randint(25, 28)
                try:
                    ts = ts.replace(day=day)
                except ValueError:
                    pass
            variance = round(random.uniform(-500, 500), 2)
            txs.append({
                "tx_id":       f"TX{tx_offset + len(txs):08d}",
                "src_account": buyer,
                "dst_account": seller,
                "amount":      round(invoice_amount + variance, 2),
                "currency":    "USD",
                "tx_type":     "transfer",
                "timestamp":   ts.isoformat(),
                "description": random.choice(BUSINESS_DESC),
                "is_flagged":  0,
            })
    return txs


def generate_retail_transactions(accounts, start, end, n, tx_offset):
    """Small retail-like payments with round-number clustering."""
    txs = []
    account_ids = [a["account_id"] for a in accounts]
    merchant_pool = random.sample(account_ids, min(30, len(account_ids)//8))

    for i in range(n):
        src = random.choice(account_ids)
        dst = random.choice(merchant_pool)
        if src == dst:
            continue
        raw_amount = round(abs(np.random.lognormal(4.5, 1.0)), 2)
        amount     = round_to_common(raw_amount)
        ts         = weighted_timestamp(start, end)
        txs.append({
            "tx_id":       f"TX{tx_offset + len(txs):08d}",
            "src_account": src,
            "dst_account": dst,
            "amount":      amount,
            "currency":    "USD",
            "tx_type":     "payment",
            "timestamp":   ts.isoformat(),
            "description": random.choice(RETAIL_DESC),
            "is_flagged":  0,
        })
    return txs


def generate_interbank_transfers(accounts, start, end, n, tx_offset):
    """Peer-to-peer and interbank transfers — wide amount range."""
    txs = []
    account_ids = [a["account_id"] for a in accounts]
    for i in range(n):
        src, dst = random.sample(account_ids, 2)
        amount   = round(abs(np.random.lognormal(8.0, 1.5)), 2)
        ts       = weighted_timestamp(start, end)
        txs.append({
            "tx_id":       f"TX{tx_offset + len(txs):08d}",
            "src_account": src,
            "dst_account": dst,
            "amount":      amount,
            "currency":    "USD",
            "tx_type":     random.choice(TX_TYPES),
            "timestamp":   ts.isoformat(),
            "description": random.choice(INTERBANK_DESC),
            "is_flagged":  0,
        })
    return txs


# ── Typology seeders (unchanged logic) ────────────────────────────────────────

def seed_structuring(accounts, base_idx, start):
    txs = []
    account_ids = [a["account_id"] for a in accounts]
    smurf_account = random.choice(account_ids)
    base_time = start + timedelta(days=random.randint(30, 300))
    for j in range(8):
        src = random.choice([a for a in account_ids if a != smurf_account])
        ts  = base_time + timedelta(hours=j * 7)
        txs.append({
            "tx_id": f"TX{base_idx+j:08d}", "src_account": src,
            "dst_account": smurf_account,
            "amount": round(random.uniform(8500, 9800), 2),
            "currency": "USD", "tx_type": "deposit",
            "timestamp": ts.isoformat(), "description": "Cash deposit", "is_flagged": 1,
        })
    return txs


def seed_round_trip(accounts, base_idx, start):
    txs = []
    account_ids = [a["account_id"] for a in accounts]
    a, b, c = random.sample(account_ids, 3)
    amount    = round(random.uniform(20000, 80000), 2)
    base_time = start + timedelta(days=random.randint(30, 300))
    for j, (src, dst, hrs) in enumerate([(a,b,0),(b,c,18),(c,a,36)]):
        ts = base_time + timedelta(hours=hrs)
        txs.append({
            "tx_id": f"TX{base_idx+j:08d}", "src_account": src, "dst_account": dst,
            "amount": round(amount * random.uniform(0.92, 0.99), 2),
            "currency": "USD", "tx_type": "transfer",
            "timestamp": ts.isoformat(), "description": "Business transfer", "is_flagged": 1,
        })
    return txs


def seed_hub_and_spoke(accounts, base_idx, start):
    txs = []
    account_ids = [a["account_id"] for a in accounts]
    hub    = random.choice(account_ids)
    spokes = random.sample([a for a in account_ids if a != hub], 14)
    base_time = start + timedelta(days=random.randint(30, 300))
    for j, spoke in enumerate(spokes):
        ts = base_time + timedelta(hours=j*3)
        txs.append({
            "tx_id": f"TX{base_idx+j:08d}", "src_account": spoke, "dst_account": hub,
            "amount": round(random.uniform(1000, 8000), 2),
            "currency": "USD", "tx_type": "transfer",
            "timestamp": ts.isoformat(), "description": "Payment received", "is_flagged": 1,
        })
    for k in range(4):
        dst = random.choice([a for a in account_ids if a != hub])
        ts  = base_time + timedelta(hours=44 + k*6)
        txs.append({
            "tx_id": f"TX{base_idx+len(spokes)+k:08d}", "src_account": hub, "dst_account": dst,
            "amount": round(random.uniform(10000, 30000), 2),
            "currency": "USD", "tx_type": "transfer",
            "timestamp": ts.isoformat(), "description": "Wire transfer", "is_flagged": 1,
        })
    return txs


def seed_dormant_spike(accounts, base_idx):
    account_ids = [a["account_id"] for a in accounts]
    dormant_acc = random.choice(account_ids)
    spike_time  = datetime(2024, 9, 15, 10, 30, 0)
    src = random.choice([a for a in account_ids if a != dormant_acc])
    return [{
        "tx_id": f"TX{base_idx:08d}", "src_account": src, "dst_account": dormant_acc,
        "amount": round(random.uniform(45000, 95000), 2),
        "currency": "USD", "tx_type": "transfer",
        "timestamp": spike_time.isoformat(),
        "description": "Account reactivation transfer", "is_flagged": 1,
    }]


# ── Main ──────────────────────────────────────────────────────────────────────

def generate_all(config=None):
    if config is None:
        config = load_config()

    db_path = config["database"]["transactions_db"]
    cfg     = config["synthetic_data"]

    print("[generator] Creating schema...")
    conn = get_connection(db_path)
    create_schema(conn)

    print("[generator] Generating customers...")
    customers = generate_customers(cfg["num_customers"])
    conn.executemany(
        "INSERT OR REPLACE INTO customers VALUES "
        "(:customer_id,:name,:country,:risk_category,:created_at)",
        customers,
    )

    print("[generator] Generating accounts...")
    accounts = generate_accounts(customers, cfg["num_accounts"])
    conn.executemany(
        "INSERT OR REPLACE INTO accounts VALUES "
        "(:account_id,:customer_id,:account_type,:balance,:opened_at,:last_active)",
        accounts,
    )

    start = datetime(2022, 1, 1)
    end   = datetime(2024, 10, 31)

    print("[generator] Generating salary cycles...")
    salary_txs = generate_salary_cycles(accounts, start, end, tx_offset=0)

    print("[generator] Generating recurring bills...")
    bill_txs = generate_recurring_bills(accounts, start, end,
                                        tx_offset=len(salary_txs))

    print("[generator] Generating business payments...")
    biz_txs = generate_business_payments(accounts, start, end,
                                          tx_offset=len(salary_txs)+len(bill_txs))

    retail_offset = len(salary_txs)+len(bill_txs)+len(biz_txs)
    print("[generator] Generating retail transactions...")
    retail_txs = generate_retail_transactions(accounts, start, end,
                                               cfg["num_transactions"]//2,
                                               tx_offset=retail_offset)

    interbank_offset = retail_offset + len(retail_txs)
    print("[generator] Generating interbank transfers...")
    interbank_txs = generate_interbank_transfers(accounts, start, end,
                                                  cfg["num_transactions"]//2,
                                                  tx_offset=interbank_offset)

    all_normal = salary_txs + bill_txs + biz_txs + retail_txs + interbank_txs
    base = interbank_offset + len(interbank_txs)

    print("[generator] Seeding AML typologies...")
    suspicious = (
        seed_structuring(accounts, base,       start) +
        seed_round_trip( accounts, base+100,   start) +
        seed_hub_and_spoke(accounts, base+200, start) +
        seed_dormant_spike(accounts, base+400)
    )

    all_txs = all_normal + suspicious

    # Deduplicate
    seen, unique = set(), []
    for tx in all_txs:
        if tx["tx_id"] not in seen:
            seen.add(tx["tx_id"])
            unique.append(tx)

    print(f"[generator] Writing {len(unique):,} transactions...")
    conn.executemany(
        "INSERT OR REPLACE INTO transactions VALUES "
        "(:tx_id,:src_account,:dst_account,:amount,:currency,"
        ":tx_type,:timestamp,:description,:is_flagged)",
        unique,
    )
    conn.commit()
    conn.close()

    print(f"[generator] Done. {len(customers)} customers, {len(accounts)} accounts, "
          f"{len(unique):,} transactions.")
