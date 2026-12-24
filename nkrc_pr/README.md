# NKRC Payment Release (PR) generator

Upload the approved **ES** and the publisher's **invoice** -> Ollama reads them -> you review a form -> data is saved in
**SQLite** -> editable **`es/<year>/<publisher>_PR_csir.py`** scripts (and `_dst`, `_moes`) are written and run to give the PR PDF.

## Run
    pip install -r requirements.txt
    python run.py            # open http://127.0.0.1:5000

Ollama: install it, `ollama serve`, then pull a vision model for scanned ES files and a text model, e.g.
    ollama pull qwen2.5vl:7b
    ollama pull qwen2.5:7b
Models are auto-picked from what is installed (override in Settings). Without Ollama the form still works by hand, and
text-based invoices are still read by a built-in parser.  **Always check the yellow (auto-filled) fields.**

## Where things are
| What | Where |
|---|---|
| Database (open in SQLiteStudio) | `data/nkrc_pr.db`  - daily copies in `data/backups/` |
| Uploaded ES / invoices | `es/<year>/_source/` |
| PR scripts + PDFs | `es/<year>/<publisher>_PR_csir.py / .pdf` (`_dst`, `_moes` when that part has an amount) |
| Older versions of edited scripts | `es/<year>/_history/` |
| Default wording of every page | `nkrc/pr_engine/text_defaults.py` |
| Form A2 code table | `nkrc/pr_engine/a2_form.py` |

## Database (SQLiteStudio)
`publishers` (master + bank), `payment_requests` (one row per year + publisher + invoice, with a snapshot of the bank
details used), `es_lines`, `documents` (uploads + what the AI returned), `generated_files`, `audit_log` (every field change,
old -> new), `settings`. Nothing is ever deleted: "Hide record" is a soft delete. Years simply coexist in the same tables
(`year` column); a new year needs no setup. Schema upgrades run automatically via `PRAGMA user_version` (a backup is taken first).
You may edit rows in SQLiteStudio while the app is closed; use the web form while it is running.

## Editing a PR by hand
Open `es/2026/<publisher>_PR_csir.py`: `DATA` = names/numbers, `TEXT` = wording of each page, `PAGES` = which pages.
Run `python <file>.py` to rebuild its PDF. Regenerating from the web app archives your edited file to `_history/` first.

## How amounts are computed (matches both sample PRs to the paisa)
GST = main x rate%; INR main = round(main x fx); INR GST = round(main x rate% x fx); INR total = round(main x (1+rate%) x fx);
voucher / "Encl." INR = total rounded to whole rupees. Rows can differ from the total by a paisa, as in your samples.
Payment modes: `WIRE` (foreign currency + GST under RCM to the Tax Authority, includes the Canara Bank letter, Annexure I,
declarations and Form A2) and `NEFT` (INR to the publisher, GST reimbursed; note, OM, voucher, bill, certification).

## Assumptions to check
* DST / MoES PRs reuse the CSIR wording with that part's budget head / institutes from Settings -> parts (no sample was available).
* File numbers: `NKRC/08(<PubID>)/<series>/<year>/PR` (series CSIR or CSIR-LL, DST, MoES).
* Obvious typos in the sample forms were corrected in the default wording (e.g. "foriegn", "Administartion", "Mode of Revenue").


## ES tables copied into the Office Memorandum
The OM prints the ES's own tables exactly as they are: the main (top-most) table, the text under it, and the
"Payment Plan for <part> Part" table with the text under it. 

* **Text-layer ES PDF** - the tables are read directly with PyMuPDF (exact).
* **Scanned ES PDF** - the ruled tables are found on the page and cut out as pictures (no AI needed, cannot misread a digit);
  the OM prints those pictures by default - the main table with the note under it, and the payment-plan table with its heading and notes.
  The Ollama vision model (e.g. `ollama pull qwen2.5vl:7b`) also types them out; switch "Print in the OM as" to *Typed table* in
  the form if you want to edit cells (merged cells stay merged).
* They are stored in the database (`payment_requests.es_tables_json`) and written as plain text into each generated
  script, in `DATA["es_tables"]` - edit a cell there and re-run the script. `DATA["es_tables"] = None` prints the
  computed tables instead. Untick "Print these ES tables in the OM" on the form for the same effect.
* DST / MoES parts: the main table is the same; the plan table is the one headed for that part (if the ES has none,
  the computed plan table is printed).
* Existing records: open the record -> "Re-read the tables from the stored ES" -> Regenerate.
* The database upgrades itself on start (a backup is taken first); nothing is lost.
* **If a table is missing or cut wrongly:** in the form, open "Mark the tables on the ES page myself", drag a rectangle round the
  table on the ES page and press "Use as the MAIN table" or "Use as the PAYMENT PLAN table for <part>". Save, then generate.
