# AML Transaction Monitoring System

A Python-based Anti-Money Laundering (AML) transaction monitoring system that combines **rule-based detection**, **machine learning anomaly detection**, and **graph network analysis** to identify suspicious financial activity and generate draft SAR narratives.

Built as a portfolio project demonstrating applied AML domain knowledge — not just code.

---

## What This Project Demonstrates

This project is designed to reflect the analytical thinking of an AML/compliance professional, not just a programmer. It covers:

- **Regulatory grounding**: each detection rule maps to a named FATF typology and regulatory obligation
- **Operational realism**: the alert queue, risk tiering, and SAR generator mirror real AML analyst workflows
- **Methodological depth**: three complementary detection approaches are combined, as in commercial platforms like Quantexa, NICE Actimize, and Oracle FCCM
- **Explainability**: every alert includes a plain-language reason and regulatory citation — a non-negotiable requirement for MLRO sign-off

---

## AML Typologies Covered

Each detection engine is mapped to recognised FATF money laundering typologies:

### 1. Structuring (Smurfing)
**Typology**: Deliberate sub-threshold transaction structuring to avoid Currency Transaction Report (CTR) obligations.  
**Regulatory basis**: 31 CFR § 1010.314 (US Bank Secrecy Act), JMLSG Guidance Part I (UK), FATF 40 Recommendations R.29.  
**Detection method**: Rule engine — flags multiple deposits in the $8,000–$9,999 band within a configurable time window to the same destination account.

### 2. Layering — Circular Fund Movement
**Typology**: Funds returned to their point of origin via a chain of intermediary accounts, obscuring the audit trail.  
**Regulatory basis**: FATF Report on Professional Money Laundering (2018); AMLD6 Recital 6 (EU).  
**Detection method**: Graph engine — detects directed cycles (A → B → C → A) in the transaction network. The presence of a cycle within 72 hours is a primary indicator of the layering stage.

### 3. Hub-and-Spoke Aggregation
**Typology**: A central account aggregating funds from multiple unrelated sources before dispersal — characteristic of the placement-to-layering transition.  
**Regulatory basis**: FATF Guidance on Beneficial Ownership (2023); FinCEN Advisory FIN-2014-A007.  
**Detection method**: Graph engine — accounts with in-degree or out-degree significantly above the population average are flagged as potential aggregation hubs.

### 4. Pass-Through / Shell Account Activity
**Typology**: Accounts that receive and immediately re-transmit funds, retaining little or no balance. Characteristic of shell companies used in layering schemes.  
**Regulatory basis**: FATF Guidance on Beneficial Ownership (2023); EU AMLD5 Article 30.  
**Detection method**: Graph engine — accounts retaining less than 10% of total inflows are flagged as potential pass-throughs.

### 5. Dormant Account Exploitation
**Typology**: Sudden, large-value activity on an account that has been inactive for an extended period. Indicator of account takeover or third-party use of abandoned accounts.  
**Regulatory basis**: FATF RBA Guidance for the Banking Sector (2014), Annex 1 — Customer Risk Indicators; PRA/FCA Dear CEO Letters on financial crime controls.  
**Detection method**: Rule engine — accounts inactive for 180+ days that suddenly receive a transaction 5× their historical average are flagged.

### 6. High-Velocity Layering
**Typology**: Abnormally high transaction frequency or volume from a single account within a short period. Often indicates rapid movement of funds to frustrate tracing.  
**Regulatory basis**: FATF 40 Recommendations R.10 (Ongoing Due Diligence); EBA Guidelines on ML/TF Risk Factors (2021).  
**Detection method**: Rule engine — accounts exceeding configurable count (10 transactions) or volume ($50,000) thresholds within 24 hours.

### 7. Statistical Anomalies (Unclassified)
**Typology**: Patterns that deviate significantly from normal behaviour but do not match a specific pre-defined typology. May indicate novel laundering techniques.  
**Regulatory basis**: FATF Guidance on the Risk-Based Approach (2023) — institutions should not rely solely on rule-based systems.  
**Detection method**: ML engine (Isolation Forest) — assigns an anomaly score to every transaction based on its distance from the statistical norm across six behavioural features.

---

## System Architecture

```
┌─────────────────────────────────────────────────────────┐
│                      Data Layer                         │
│   Synthetic generator · SQLite · 5,000+ transactions   │
└────────────────────────┬────────────────────────────────┘
                         │
         ┌───────────────┼───────────────┐
         ▼               ▼               ▼
  ┌─────────────┐ ┌─────────────┐ ┌─────────────┐
  │ Rule Engine │ │  ML Engine  │ │Graph Engine │
  │             │ │             │ │             │
  │ Thresholds  │ │  Isolation  │ │  NetworkX   │
  │ Velocity    │ │   Forest    │ │  Hubs/Cycles│
  │ Structuring │ │  Anomaly    │ │  Passthru   │
  └──────┬──────┘ └──────┬──────┘ └──────┬──────┘
         └───────────────┼───────────────┘
                         ▼
              ┌─────────────────────┐
              │    Alert Engine     │
              │  Score fusion (40%  │
              │  rules / 35% ML /   │
              │  25% graph)         │
              │  Risk tiering       │
              │  Deduplication      │
              └──────────┬──────────┘
                         │
              ┌──────────┴──────────┐
              │   Streamlit Dashboard│
              │  Overview · Alerts  │
              │  Drilldown · Graph  │
              │  SAR Generator      │
              └─────────────────────┘
```

---

## Quick Start

```bash
# 1. Clone the repository
git clone https://github.com/yourusername/aml-monitor.git
cd aml-monitor

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run the full pipeline (generates data + detects + stores alerts)
python run.py

# 4. Launch the dashboard
streamlit run dashboard/app.py
```

The pipeline runs entirely locally. No API keys or external services required.

---

## Project Structure

```
aml-monitor/
├── config/
│   └── settings.yaml          # All thresholds and parameters — no code changes needed
├── data/
│   └── generator.py           # Synthetic data with seeded AML typologies
├── engines/
│   ├── rules.py               # Rule-based detection engine
│   ├── ml_engine.py           # Isolation Forest anomaly detection
│   └── graph_engine.py        # NetworkX graph analysis
├── alerts/
│   ├── aggregator.py          # Score fusion and alert storage
│   └── sar_generator.py       # Draft SAR narrative generator
├── dashboard/
│   └── app.py                 # Streamlit multi-page dashboard
├── tests/
│   └── test_engines.py        # Unit tests (pytest)
├── run.py                     # Single entry point
└── requirements.txt
```

---

## Dashboard Pages

| Page | Description |
|---|---|
| **Overview** | KPI metrics, alert volume over time, engine coverage breakdown |
| **Alert Queue** | Filterable alert list by risk tier, engine, and status |
| **Transaction Drilldown** | Account-level transaction history and scatter plot |
| **Graph Explorer** | Interactive network visualisation of account relationships |
| **SAR Generator** | Draft SAR narrative with regulatory citations, downloadable as .txt |

---

## Configuration

All detection thresholds are in `config/settings.yaml`. No code changes are needed to tune the system:

```yaml
rules:
  large_cash_threshold: 10000     # CTR threshold (USD)
  structuring_band_low: 8000      # Smurfing detection window — low
  structuring_band_high: 9999     # Smurfing detection window — high
  velocity_max_transactions: 10   # Max transactions per 24h before flagging

alerts:
  score_weights:
    rules: 0.40
    ml: 0.35
    graph: 0.25
  risk_thresholds:
    high: 0.75
    medium: 0.55
    low: 0.30
```

---

## Running Tests

```bash
pytest tests/ -v
```

---

## SAR Narrative Generator

The SAR generator produces a draft narrative for any alert, structured according to the required elements of a SAR filing under:
- **US**: 31 CFR § 1020.320 (FinCEN SAR)
- **UK**: POCA 2002 s.330 / NCA SAR regime
- **EU**: AMLD6 Article 33

Each draft includes:
1. Subject and counterparty account information
2. Transaction details and detection findings
3. Suspected typology with FATF regulatory citation
4. Recommended pre-filing analyst actions (sanctions screening, PEP check, tipping-off warning)
5. MLRO sign-off block

> ⚠️ All drafts require review and approval by a qualified MLRO before filing. The tipping-off prohibition applies.

---

## Technical Notes

**Why Isolation Forest?**  
Isolation Forest is an unsupervised algorithm — it requires no labelled fraud examples. This is realistic for AML, where confirmed cases are rare and retrospective. It produces a continuous score rather than a binary flag, which supports risk-based prioritisation.

**Why graph analysis?**  
Individual transaction rules cannot detect laundering that is engineered to look normal at the transaction level. Graph analysis exposes structural patterns — circular flows, aggregation hubs — that only become visible when the entire network is analysed simultaneously.

**Explainability**  
Every alert includes a plain-language reason alongside its score. This is a deliberate design choice: regulators and MLROs require that automated alerts can be explained and defended. A score without a reason is not actionable.

---

## Limitations and Honest Caveats

This is a **portfolio and learning project**. It simplifies several things that production AML systems handle differently:

- The synthetic data, while realistic in structure, does not reflect the complexity of real transaction datasets
- The ML model is trained on the same data it scores — in production, models are trained on historical data and scored on new data
- Graph cycle detection has performance limits on very large graphs — production systems use specialised graph databases (Neo4j, TigerGraph)
- The SAR generator produces drafts only — production SAR tools integrate directly with FIU submission portals (FinCEN BSA E-Filing, NCA SARS)

---

## Author

Built by [Your Name] — AML & Compliance Consultant.  
Background in financial crime compliance, regulatory frameworks, and legal analysis.  
This project reflects domain knowledge translated into a working technical system.

---

## References

- FATF 40 Recommendations (2023 update)
- FATF Guidance on the Risk-Based Approach for the Banking Sector (2014)
- FATF Report on Professional Money Laundering (2018)
- FATF Guidance on Beneficial Ownership (2023)
- FinCEN BSA/AML Examination Manual
- JMLSG Guidance for the UK Financial Sector (2023)
- EBA Guidelines on ML/TF Risk Factors (EBA/GL/2021/02)
- EU Anti-Money Laundering Directive 6 (AMLD6)
