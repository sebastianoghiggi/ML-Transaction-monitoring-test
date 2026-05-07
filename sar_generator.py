"""
alerts/sar_generator.py
-----------------------
Generates draft Suspicious Activity Report (SAR) narratives from alert data.

A SAR narrative is the written section of a SAR filing that describes the
suspicious activity, the basis for suspicion, the accounts involved, and the
recommended next steps. It is the most critical — and most time-consuming —
part of the SAR process for AML analysts.

Regulatory basis:
  - US: 31 CFR § 1020.320 (BSA SAR requirements for financial institutions)
  - UK: POCA 2002 s.330 / NCA SAR reporting regime
  - EU: AMLD6 Article 33 (FIU reporting obligations)

  All regimes require that SARs include: a description of the suspicious
  activity, the reason it is suspicious, the accounts/persons involved,
  and the time period covered.

This module generates a structured draft narrative. It is intended as a
starting point for a human analyst, NOT as a final filing. All SARs must
be reviewed and approved by a qualified MLRO or compliance officer before
submission to the relevant FIU.
"""

import sqlite3
import pandas as pd
import yaml
import os
from datetime import datetime

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "settings.yaml")


def load_config() -> dict:
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def load_alert(alert_id: str, config: dict) -> dict | None:
    conn = sqlite3.connect(config["database"]["alerts_db"])
    row = conn.execute(
        "SELECT * FROM alerts WHERE alert_id = ?", (alert_id,)
    ).fetchone()
    conn.close()
    if not row:
        return None
    cols = [
        "alert_id", "tx_id", "src_account", "dst_account", "amount",
        "timestamp", "composite_score", "risk_tier", "engines_fired",
        "primary_reason", "all_reasons", "status", "created_at",
        "reviewed_by", "reviewed_at", "disposition",
    ]
    return dict(zip(cols, row))


def load_account_context(account_id: str, config: dict) -> dict:
    """Pull customer and account details for the SAR narrative."""
    conn = sqlite3.connect(config["database"]["transactions_db"])
    row = conn.execute("""
        SELECT a.account_id, a.account_type, a.balance, a.opened_at,
               c.customer_id, c.name, c.country, c.risk_category
        FROM accounts a
        JOIN customers c ON a.customer_id = c.customer_id
        WHERE a.account_id = ?
    """, (account_id,)).fetchone()

    tx_stats = conn.execute("""
        SELECT COUNT(*) as tx_count,
               SUM(amount) as total_out,
               MIN(timestamp) as first_tx,
               MAX(timestamp) as last_tx
        FROM transactions WHERE src_account = ?
    """, (account_id,)).fetchone()

    conn.close()

    if not row:
        return {"account_id": account_id, "error": "Account not found"}

    return {
        "account_id": row[0],
        "account_type": row[1],
        "balance": row[2],
        "opened_at": row[3],
        "customer_id": row[4],
        "customer_name": row[5],
        "country": row[6],
        "risk_category": row[7],
        "tx_count": tx_stats[0] if tx_stats else 0,
        "total_out": tx_stats[1] if tx_stats else 0,
        "first_tx": tx_stats[2] if tx_stats else "N/A",
        "last_tx": tx_stats[3] if tx_stats else "N/A",
    }


def classify_typology(engines_fired: str, all_reasons: str) -> tuple[str, str]:
    """
    Map engine findings to a recognised FATF money laundering typology.
    Returns (typology_name, fatf_reference).
    """
    reasons_lower = all_reasons.lower()

    if "structuring" in reasons_lower or "smurfing" in reasons_lower:
        return (
            "Structuring / Smurfing",
            "FATF Typology: Structuring (ML/TF Typologies 2023, Section 3.2). "
            "The deliberate breaking up of transactions to avoid CTR thresholds "
            "is a primary red flag under 31 CFR § 1010.314 (US) and JMLSG guidance (UK)."
        )
    elif "circular" in reasons_lower or "cycle" in reasons_lower or "round-trip" in reasons_lower:
        return (
            "Layering — Circular Fund Movement",
            "FATF Typology: Layering via circular transactions (FATF Report on "
            "Professional Money Laundering, 2018). Funds returned to origin via "
            "intermediary accounts are the defining pattern of the layering stage."
        )
    elif "hub" in reasons_lower or "pass-through" in reasons_lower:
        return (
            "Aggregation / Shell Account Activity",
            "FATF Typology: Use of shell companies and pass-through accounts "
            "(FATF Guidance on Beneficial Ownership, 2023). High-volume aggregation "
            "with rapid disbursement is consistent with the placement-to-layering transition."
        )
    elif "dormant" in reasons_lower:
        return (
            "Dormant Account Exploitation",
            "FATF Red Flag: Sudden activity on a previously dormant account "
            "(FATF RBA Guidance for Banking Sector, 2014, Annex 1). Indicator of "
            "account takeover or third-party access."
        )
    elif "velocity" in reasons_lower:
        return (
            "High-Velocity Transaction Pattern",
            "FATF Red Flag: Abnormal transaction frequency inconsistent with "
            "the customer's profile (FATF 40 Recommendations, R.10 — CDD). "
            "Velocity anomalies often indicate rapid layering."
        )
    elif "ml" in engines_fired.lower():
        return (
            "Statistical Anomaly — Unclassified Typology",
            "Machine learning anomaly detection identified this transaction as a "
            "statistical outlier. The pattern does not match a pre-defined typology. "
            "Analyst judgement required to determine regulatory relevance."
        )
    else:
        return (
            "Suspicious Transaction — Typology Under Review",
            "The detection system has flagged this transaction as suspicious. "
            "Analyst review is required to classify the applicable typology."
        )


def generate_sar_narrative(alert_id: str, config: dict | None = None) -> str:
    """
    Generate a full draft SAR narrative for a given alert.
    Returns a formatted string suitable for inclusion in a SAR filing.
    """
    if config is None:
        config = load_config()

    alert = load_alert(alert_id, config)
    if not alert:
        return f"ERROR: Alert {alert_id} not found in database."

    src_ctx = load_account_context(alert["src_account"], config)
    dst_ctx = load_account_context(alert["dst_account"], config)
    typology, fatf_ref = classify_typology(alert["engines_fired"], alert["all_reasons"])
    institution = config["sar"]["institution_name"]
    filing_date = datetime.utcnow().strftime("%d %B %Y")
    tx_date = alert["timestamp"][:10] if alert["timestamp"] else "Unknown"

    engines = alert["engines_fired"].upper().replace(",", ", ")
    score_pct = int(alert["composite_score"] * 100)

    narrative = f"""
================================================================================
DRAFT SUSPICIOUS ACTIVITY REPORT NARRATIVE
{institution}
Generated: {filing_date} | Alert ID: {alert_id} | FOR MLRO REVIEW ONLY
================================================================================

IMPORTANT DISCLAIMER
This is a system-generated DRAFT narrative. It must be reviewed, verified,
and approved by a qualified Money Laundering Reporting Officer (MLRO) or
nominated officer before any SAR is filed with the relevant FIU. Filing an
inaccurate or unsupported SAR may have legal consequences.

────────────────────────────────────────────────────────────────────────────────
SECTION 1 — SUBJECT INFORMATION
────────────────────────────────────────────────────────────────────────────────

Reporting Account (Source):
  Account ID:      {alert["src_account"]}
  Account Type:    {src_ctx.get("account_type", "N/A").title()}
  Account Opened:  {src_ctx.get("opened_at", "N/A")[:10]}
  Customer ID:     {src_ctx.get("customer_id", "N/A")}
  Customer Name:   {src_ctx.get("customer_name", "N/A")}
  Country:         {src_ctx.get("country", "N/A")}
  Risk Category:   {src_ctx.get("risk_category", "N/A").upper()}
  Historical Activity: {src_ctx.get("tx_count", 0)} transactions,
                       total outflow ${src_ctx.get("total_out", 0):,.2f}

Counterparty Account (Destination):
  Account ID:      {alert["dst_account"]}
  Account Type:    {dst_ctx.get("account_type", "N/A").title()}
  Customer Name:   {dst_ctx.get("customer_name", "N/A")}
  Country:         {dst_ctx.get("country", "N/A")}
  Risk Category:   {dst_ctx.get("risk_category", "N/A").upper()}

────────────────────────────────────────────────────────────────────────────────
SECTION 2 — TRANSACTION DETAILS
────────────────────────────────────────────────────────────────────────────────

  Transaction ID:     {alert["tx_id"]}
  Transaction Date:   {tx_date}
  Amount:             USD {alert["amount"]:,.2f}
  Direction:          {alert["src_account"]} → {alert["dst_account"]}
  Alert Risk Tier:    {alert["risk_tier"]}
  Composite Score:    {score_pct}/100
  Detection Engines:  {engines}

────────────────────────────────────────────────────────────────────────────────
SECTION 3 — DESCRIPTION OF SUSPICIOUS ACTIVITY
────────────────────────────────────────────────────────────────────────────────

Suspected Typology: {typology}

The transaction monitoring system flagged transaction {alert["tx_id"]} dated
{tx_date} for USD {alert["amount"]:,.2f} between accounts {alert["src_account"]}
and {alert["dst_account"]} on the basis of the following findings:

{alert["all_reasons"].replace(" | ", chr(10) + chr(10))}

The composite risk score of {score_pct}/100 was computed using a weighted ensemble
of {len(alert["engines_fired"].split(","))} detection engine(s): {engines}.
{"Multiple engines corroborating the same transaction significantly increases confidence in the alert." if len(alert["engines_fired"].split(",")) > 1 else "A single engine generated this alert; corroboration from manual review is particularly important."}

────────────────────────────────────────────────────────────────────────────────
SECTION 4 — REGULATORY BASIS FOR SUSPICION
────────────────────────────────────────────────────────────────────────────────

{fatf_ref}

The activity described is inconsistent with the expected transaction profile
for an account of type '{src_ctx.get("account_type", "N/A")}' held by a
{src_ctx.get("risk_category", "N/A")}-risk customer in {src_ctx.get("country", "N/A")}.
{"The customer's country of domicile is classified as higher-risk, which heightens the obligation to file." if src_ctx.get("country") in ["AE", "MX", "BR"] else ""}

────────────────────────────────────────────────────────────────────────────────
SECTION 5 — RECOMMENDED ANALYST ACTIONS
────────────────────────────────────────────────────────────────────────────────

Prior to filing, the reviewing MLRO should:

  1. Verify transaction details against source system records.
  2. Review the full transaction history for both accounts over the past
     12 months for corroborating patterns.
  3. Check both customers against current sanctions lists (OFAC SDN,
     HM Treasury, EU Consolidated List) and PEP databases.
  4. Determine whether a tipping-off risk exists before making any
     enquiries with the customer (POCA 2002 s.333A / 31 CFR § 1020.320(e)).
  5. If filing is confirmed: complete the appropriate national SAR form
     (FinCEN SAR / NCA SARS / goAML as applicable) and file within
     the regulatory deadline (US: 30 days from detection; UK: as soon
     as practicable; EU: per national transposition of AMLD6).
  6. Retain all supporting documentation for a minimum of 5 years
     in accordance with record-keeping requirements.

  Do NOT discuss this matter with the subject customer or any
  unauthorised third party (tipping-off prohibition).

────────────────────────────────────────────────────────────────────────────────
SECTION 6 — SIGN-OFF
────────────────────────────────────────────────────────────────────────────────

  Draft prepared by:    AML Monitoring System (automated)
  Draft prepared on:    {filing_date}
  MLRO review status:   PENDING
  MLRO signature:       ___________________________
  Date of review:       ___________________________
  Filing decision:      [ ] File SAR  [ ] No reasonable grounds  [ ] Escalate

================================================================================
END OF DRAFT NARRATIVE — {alert_id}
================================================================================
"""
    return narrative.strip()


def generate_all_high_risk_sars(config: dict | None = None) -> list[str]:
    """Generate draft SAR narratives for all HIGH-tier alerts."""
    if config is None:
        config = load_config()
    conn = sqlite3.connect(config["database"]["alerts_db"])
    rows = conn.execute(
        "SELECT alert_id FROM alerts WHERE risk_tier = 'HIGH' ORDER BY composite_score DESC"
    ).fetchall()
    conn.close()
    narratives = []
    for (alert_id,) in rows:
        narratives.append(generate_sar_narrative(alert_id, config))
    return narratives


if __name__ == "__main__":
    cfg = load_config()
    conn = sqlite3.connect(cfg["database"]["alerts_db"])
    first = conn.execute("SELECT alert_id FROM alerts ORDER BY composite_score DESC LIMIT 1").fetchone()
    conn.close()
    if first:
        print(generate_sar_narrative(first[0], cfg))
    else:
        print("No alerts found. Run the full pipeline first.")
