# NKRC Workbench — Expenditure Sanction + Payment Release in one package

One start window, one dashboard, two tools that are now linked:

```
 1  Expenditure Sanction (ES)        2  Payment Release (PR)
    Minutes / PO / Invoice  ->  ES      approved ES + invoice  ->  PR + OM + certificates
              \________ the ES data is carried into the PR, nothing is typed twice ________/
```

## Start
* **Windows:** double-click `run_suite_windows.bat`      * **Linux/Mac:** `./run_suite_linux_mac.sh`
* Browser opens at **http://127.0.0.1:5000** (the start window). Stop with Ctrl+C.
* The ES tool lives at `/es`, the PR tool at `/pr` — both still work exactly as before, and now have a **Home** link.
* Needs Python 3.10+. Tesseract (for scanned ES inputs) and Ollama (optional AI) as described in `nkrc_es_system/README.md` and `nkrc_pr/README.md`.

## One database, one look
* **One database file:** `data/nkrc.db` holds the ES tables, the PR tables and the ES↔PR links. Back up that one file (plus the `nkrc_es_system/uploads|outputs` and `nkrc_pr/es` folders).
* **One dark theme** on the start window, the ES tool and the PR tool, whatever your Windows colour setting is. Its source is `theme/nkrc-dark.css`; after editing it run `python sync_theme.py` to copy it into the three apps.

## Moving your existing work in
Copy the old folders in, then start as usual — on the first start the old databases are **merged into `data/nkrc.db`** (copy only; the old files are never changed, and nothing is merged twice):

| from the old ES tool                 | into                      |
|--------------------------------------|---------------------------|
| `data/`, `uploads/`, `outputs/`      | `nkrc_es_system/`         |
| **from the old PR tool**: `data/`, `es/` | `nkrc_pr/`            |
| (from the first workbench version) `hub_data/` | `hub_data/`     |

The terminal prints `[database] merged N rows from the old PR/ES database` when it happens.

## Money on the dashboard
* **Total amount spent** = the final INR amount of every PR part that has been *generated*: invoice + GST at the PR's exchange rate, rounded to the rupee (exactly the voucher amount the PR itself prints), with the GST part shown too.
* **PR drafted** = PR parts not generated yet; **ES done, PR not made** = estimate from the ES amounts at the ES exchange rate and GST.
* Broken down by part (CSIR / DST / MoES) and by year; each purchase row shows its own final amount.

## The sequence
| stage                | meaning                                                           |
|----------------------|-------------------------------------------------------------------|
| ES in progress       | ES uploaded / being reviewed, not generated yet                  |
| ES done · PR pending | ES generated; **Create PR →** makes the PR draft from it         |
| PR in progress       | PR draft exists (check it, press Generate)                       |
| PR generated         | PR scripts + PDFs produced (links to the PDFs on the dashboard)  |

**Create PR from an ES** carries over: publisher (bank details from the PR publishers list), year, financial year, invoice no. & date,
currency, exchange rate, GST % and treatment (reimbursement → REIMBURSE, reverse charge → RCM), subscription period, ES number & date,
CSIR / DST / MoES amounts, lab counts (e.g. `CSIR-19`, `DST-3 #` when DST funds were pending) and the budget head.
The Office Memorandum gets the ES's **own two tables as real tables** (the invoice table + "Payment Plan for … Part", rebuilt from the ES data with the same cells, merged cells and words as the ES Excel) — sharp at any zoom, no picture. For a PR whose ES was *not* made in this system (a scanned ES uploaded in the PR tool) the tables are still cut from the scan as pictures (now at 300 dpi and sharpened). On a linked PR's *compare* page, **Use the ES's own tables in the Office Memorandum** swaps a picture for the real tables. You can still attach the signed ES scan (kept with the PR as a document).
If the publisher name is not in the PR publishers list you pick it once (and it is remembered as an alias) or add it as new.

## How ES and PR get linked
1. **Created from the ES** — linked at once.
2. **Automatically** — a PR whose ES number has the same serial + year (e.g. `NKRC/08(14)/…/2026/ES`), or the same invoice number in the same year, is linked on the next dashboard load.
3. **By hand** — PRs with no ES show a *Link to ES…* box; *unlink* undoes any link (an undone automatic link is not re-made).

Linked rows are checked for differences (invoice number, currency, year, amounts per part); a ⚠ appears on the dashboard and the *compare* page shows ES and PR side by side.

## Folders
```
run_suite.py  run_suite_windows.bat  run_suite_linux_mac.sh  requirements.txt  sync_theme.py
data/nkrc.db      the ONE database (created on first start)
theme/            nkrc-dark.css - the shared dark theme
hub/              start window, dashboard, linking (this package)
nkrc_es_system/   Expenditure Sanction tool (unchanged apart from small hooks: Home link, link banner, mount-safe URLs)
nkrc_pr/          Payment Release tool    (same small hooks)
tests/test_hub.py end-to-end test of the whole chain (runs on a throw-away copy)
```
Tests: `python tests/test_hub.py`, `python tests/test_unify.py`; the PR tool's own tests: `cd nkrc_pr && python tests/test_web.py` (and the other `tests/test_*.py`).
Back up by copying the whole folder.

## Speed, and why it no longer hangs

* **PR extraction** runs in the background (progress page with a *Skip - open an empty form* button). All AI work for one
  upload is limited to about 70 s (75 s per call, whatever an old stored setting says). Text-layer invoices are read by rules
  with no AI at all; scanned ES tables are copied as pictures (no AI); the vision model is used only for scanned PDFs, on at
  most 2 pages at 110 dpi. If the model is slow or missing you get the form straight away with a clear message.
* **ES upload** runs the instant parsers; scanned pages are OCR'd 2-3 at a time (never more, so the PC stays usable). The local
  AI reading/indexing is now **optional** (tick the box on the upload page, or set `NKRC_ES_AI=1`); the "Ask a question" box
  indexes the first time you use it.
* The dashboard is cached until the database changes.

## Document editors

* **PR**: open a record → *Edit the document wording and tables…*. Every sentence of every page is editable (changes are per PR,
  marked amber, with *reset to default*), and the ES tables printed in the Office Memorandum can get rows/columns added or
  removed. *Save & regenerate PDF* rewrites the script and the PDF.
* **ES**: on the result page → *Edit the document here*. Any cell can be changed; rows and columns can be inserted/deleted
  (merged cells and sizes move along; formulas are not rewritten - check them). The original is kept and can be restored.
  Re-generating from the review form starts from scratch.
