# VDA Data Quality Cockpit

A **Streamlit app that shows automotive suppliers and freight carriers how well their
logistics EDI messages conform to the VW/Audi VDA guideline** — with per-company
quality scores, concrete fix instructions per VDA field, an *arriving tomorrow*
urgency panel, an evidence-based fix detective, ready-to-send follow-up mails and
an offline message checker.

Originally built for **Audi plant 21 · Ingolstadt and Volkswagen** at the *AI x Data Supply Chain Hackathon @42 Berlin* with my hackathon team @cadenegr
and @abgdnv. This repository contains my personal, further-developed version of the original hackathon project.

## Development approach & contributions

The original prototype was developed during the *AI x Data Supply Chain Hackathon @42 Berlin* by my team @cadenegr, @abgdnv and me for **Audi plant 21 · Ingolstadt and Volkswagen**. Building on my teammate's (@cadenegr) initial data quality assessment dashboard, I expanded the concept into a more comprehensive Data Quality Cockpit.

My contributions focused on product development, feature conception, UI/UX design and functional expansion:

- **Product concept & UI/UX:** Developed the overall product vision, visual concept, dashboard design and user experience.
- **Team overview:** Designed a central dashboard providing an overview of data quality across suppliers and freight carriers.
- **Company performance ranking:** Introduced best- and worst-performing company rankings to make quality differences transparent.
- **Automated fix recommendations:** Expanded the original quality assessment with concrete suggestions for correcting data errors.
- **Early warning system:** Designed a proactive monitoring feature to identify critical upcoming deliveries and unresolved data quality issues.
- **Automated email notifications:** Designed and developed an email workflow that uses early warning signals to trigger proactive follow-up communication with suppliers and carriers.
- **Application structure:** Defined additional pages, navigation, user interactions and workflows.
- **Further development:** Extended and refined the original hackathon prototype into my own version of the cockpit.

**Development approach:** AI-assisted coding was used throughout the implementation. I defined the features, functional requirements, design decisions and development direction, while AI tools supported code generation and technical implementation.

## Runs in two modes:

* **Databricks App** (production): Streamlit on Databricks Apps, data in Unity Catalog
  (Delta), LLM assistant via a Databricks model endpoint + Genie space.
* **Local demo** (this repo): identical app, same SQL, on a generated DuckDB file —
  `streamlit run app.py` and you are in. The AI chatbot needs Databricks and is
  disabled locally.

---

## Quick start (local demo)

### 1. Install prerequisites (Ubuntu/Debian)

Install the required system packages:

```bash
sudo apt update
sudo apt install python3-venv python3-full
```

This step is only required once per system.

### 2. Create a virtual environment

Run this command from the project directory:

```bash
python3 -m venv .venv
```

This only needs to be done once per clone.

### 3. Activate the virtual environment

Linux / macOS:

```bash
source .venv/bin/activate
```

Windows:

```
.venv\Scripts\activate
```

Once activated, your terminal should show `(.venv)`.

### 4. Install dependencies

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 5. Start the Streamlit application

```bash
streamlit run app.py
```

The application should now open in your browser.

### Starting the project again (subsequent runs)

Once the virtual environment has been created and dependencies have been
installed, you do not need to repeat the installation steps. Simply activate
the environment and start the application:

Linux / macOS:

```bash
source .venv/bin/activate
streamlit run app.py
```

Windows:

```
.venv\Scripts\activate
streamlit run app.py
```

> **Note**
> The virtual environment keeps the app's Python packages separate from your system Python.
> On Debian/Ubuntu, installing packages globally with `pip` is restricted by design
> (`externally-managed-environment`). Always activate the project's virtual environment
> before installing dependencies.

## The demo

On first start the app generates `cockpit_data.duckdb` (via `make_dummy_data.py`) with a
full demo dataset — 30 suppliers, 20 carriers, over 4,300 messages, ~7,600 findings in
June 2026. Nothing else is needed.

You are automatically logged in as admin.

### Recommended demo flow

1. **Start page** — pick a role card, search a company, or open the folded full lists.
2. **Team overview** (admin) — *Action needed before 17 June 2026, 08:00*: which trucks
   arrive tomorrow with which problems; draft mails per firm; already-contacted state.
3. **A supplier cockpit** — score gauges (matching / completeness / format), top problems
   with the exact VDA field path and fix, trend, *fix here* suggestions from the detective
   (approve / reject / undo), past decisions, corrections editor for the remaining rules.
4. **A carrier cockpit** — same, plus placeholder detection on truck statuses.
5. **Message checker** — paste a VDA4933/4945/4987 JSON and see every rule verdict.
   Runs offline; nothing is stored.
6. A **company without errors** (e.g. *Alpha Automotive 1000*: no errors, only two
   warnings) shows how the app holds back info-level noise — info findings only appear
   once a company has no errors left.

---

## The problem

Audi exchanges logistics data with suppliers and carriers via EDI messages in three
VDA formats:

| Message | Content | Sent by |
| --- | --- | --- |
| **VDA 4933** (transport order T1) | booking: TO number, pick-up/arrival dates, parts, DUNS | supplier |
| **VDA 4945** (transport status) | truck statuses: GPS, plate, TO reference, delivery note, gate timeslot | carrier |
| **VDA 4987** (DESADV / despatch advice) | delivery note: shipment number, TO reference, despatch date, items | supplier |

The three formats must reference each other (delivery note → booking → truck) so the
plant can match truck to booking to delivery note (*DiTA matching*). If a carrier sends
`UNKNOWN` as a trip number, a supplier forgets the TO number in the delivery note, or an
arrival time is always `00:00`, trucks get checked by hand at the gate — cost and delay
for everyone.

## The original data

The production app runs on a real, fully anonymized extract from the plant:

* ~129,600 EDI messages received in **June 2026** — 2,237 transport orders (VDA 4933),
  114,377 truck statuses (VDA 4945), 12,973 delivery notes (VDA 4987) — delivered as
  JSON inside export zip files and ingested into Unity Catalog Delta tables
* **188,633 findings** from 28 rules evaluated per message
* VW/Audi **VDA guideline PDFs** parsed with AI to derive the rule catalog (see below)
* the dummy dataset in this repo mirrors the formats, severities and distributions of
  that extract (synthetic company names, part numbers, plates)

## The 28 rules

Each rule has a severity (error / warning / info), a category (matching / completeness /
format), the exact **field path** in the message, a plain-language problem text, a fix
and the business impact. Examples:

| Rule | Severity | Plain title | Impact |
| --- | --- | --- | --- |
| `ASN_TO_MISSING` | error | Delivery note doesn't say which transport booking it belongs to | truck checked by hand at the gate |
| `TS_TRANSPORTNO_PLACEHOLDER` | error | Trip number is a placeholder (UNKNOWN / FOLGT / 0) | the trip can't be identified |
| `TS_TIMESLOT_MISSING` | error | No gate time-slot number sent | without a slot the truck can't drive straight in |
| `T1_ETA_PLACEHOLDER` | info | Arrival time is always 00:00 (a default, not a plan) | Audi can't plan the unloading slot |
| `T1_ENCODING` | warning | Special characters (ä, ö, ü) arrive broken | names and addresses become unreadable |

The full catalog (all 28 rules with field paths and fixes) is embedded in
`make_dummy_data.py` (`_RULES_JSON`) and lives in the `rules` table of the app.

## How the rules are applied

* Every incoming message is **parsed as JSON** and checked against all applicable
  rules (Spark/SQL — scales to the full message volume).
* Rule violations are stored as **findings** — one row per rule × message — with
  the message key, the VDA field path, the severity and the responsible party
  (supplier or carrier).
* **DiTA matching chain**: 4933 ↔ 4945 ↔ 4987 are linked via TO number, shipment
  number and parts — a missing or wrong reference triggers the matching error rules.
* **Scores are computed from the findings**: overall quality plus
  matching / completeness / format per company.

## Architecture

```
                    Databricks (production)                     Local demo (this repo)
  ┌──────────────────────────────────────────┐   ┌──────────────────────────────┐
  │ zip exports → ingestion → Unity Catalog  │   │ make_dummy_data.py           │
  │ Delta tables (msg_*, findings, rules, …) │   │  → cockpit_data.duckdb       │
  │        ↓                                 │   │        ↓                     │
  │ Databricks App: Streamlit (this code)    │   │ streamlit run app.py         │
  │  + SQL warehouse, model endpoint, Genie  │   │  (same code, DuckDB via      │
  │                                          │   │   local_db.py, no AI parts)  │
  └──────────────────────────────────────────┘   └──────────────────────────────┘
```

`app.py` picks the engine automatically (`DATABRICKS_HOST` present → Databricks SQL
warehouse; absent → `local_db.py` attaches the DuckDB file as catalog `workspace`, so
the same three-part table names work unchanged). Small engine differences are bridged
in `local_db.py`: `:name` → `$name` placeholders, `to_date` / `collect_set` macros,
`current_timestamp()` → `now()`.

## Feature tour

* **Per-company score gauge** — quality score plus the three category scores
  (matching / completeness / format), messages sent, error-free share.
* **Top problems** — per rule: count, affected messages, severity LED, the VDA field path,
  the fix, and who must do it (IT/EDI team, carrier TMS, …). Info-level noise is hidden
  for companies that still have errors.
* **Urgency panel** — *action needed before tomorrow 08:00*: trucks arriving the next
  day and their open problems, ranked (no status at all first, then errors, then
  warnings); one-click **.eml follow-up mail drafts** per firm with deep links into its
  cockpit; contacted firms are marked and can be hidden.
* **Fix detective (suppliers)** — for delivery notes whose TO number is missing, the app
  proposes the booking it belongs to from matching part numbers and dates — with
  confidence, alternatives, and a verification log (`detective_quality`: e.g. 96.8% of
  high-confidence same-day proposals were right). **Approve / reject / undo** decisions
  are logged; the *Done* list shows history; fixes feed back into the score preview.
* **Fix detective (carriers)** — placeholder delivery-note numbers in truck statuses get
  the real delivery note proposed from the carrier's own other messages.
* **Corrections editor** — for rules without an automatic fix: note what you really sent
  (old → new value per message); corrected messages get a *corrected* chip everywhere.
* **Trend** — messages and clean share per day, per message type.
* **Message checker** — paste any VDA4933/4945/4987 JSON; every rule that can be judged
  from the message alone is checked (format, dates, DUNS, quantities, placeholders …).
  Works locally, nothing is stored.
* **AI assistant** (Databricks deployment only) — chat about your data; looks up your
  messages and problems itself, explains them and proposes fixes you can approve in-chat.

## Repo contents

| File | Purpose |
| --- | --- |
| `app.py` | the whole cockpit UI, login, role/company routing, local-mode switch |
| `urgency.py` | next-day urgency panel, mail drafts, contacted tracking |
| `fixes.py` | fix suggestions, decisions, corrections editor, detective quality |
| `checker.py` | offline VDA message checker |
| `agent.py` | the AI assistant's tools (Databricks-only feature) |
| `vw.py` | design helpers (icons, LED chips, tables) |
| `local_db.py` | DuckDB connector for local mode (placeholders, macros) |
| `make_dummy_data.py` | generates the demo dataset incl. the real 28-rule catalog |
| `.streamlit/config.toml` | light theme |
| `requirements.txt` | dependencies |

Not needed in the repo: `cockpit_data.duckdb` (generated on first run, see `.gitignore`).

## Notes

* The local demo dataset intentionally includes examples of nearly every rule so all
  views can be explored; in the real June-2026 extract some rules had zero findings
  (the basics — TO numbers, quantities, part lists — were largely sound).
* Writes in local mode (decisions, corrections, contacted marks) persist in the DuckDB
  file. Delete `cockpit_data.duckdb` to reset the demo.
* `use_container_width` deprecation warnings on newer Streamlit versions are cosmetic.

## Summary & outlook

* **Transparency** — every company sees exactly *what* is wrong, *where* in the VDA
  format, *how* to fix it and *who* is responsible.
* **Prioritization** — the urgency panel turns 188,633 findings into a daily to-do list.
* **Automation** — detective proposals + the approval workflow replace manual
  research at the gate.
* **Outlook** — continuous monitoring in production, a feedback loop to the companies,
  and an extensible rule catalog.
