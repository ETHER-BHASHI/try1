# NKRC Expenditure Sanction (ES) Generator

A fully **standalone, offline** tool that reads your Minutes of Meeting, PO, and
Invoice PDFs, pulls out the key facts (publisher, subscription period, amount,
currency, which labs), lets you review/correct everything, and then generates
a print-ready **Expenditure Sanction** document (matching your legal-note-sheet
draft) as both `.docx` (editable) and `.pdf` (print-ready) -- with the right
clauses for **CSIR**, **DST**, or **MoES**.

It runs entirely on your own computer at `http://127.0.0.1:5000`
(also written as `localhost:5000`). **No internet connection is used or
required at any point** -- not for OCR, not for document generation, nothing
is uploaded anywhere. All your data stays in the `data/` and `uploads/`
folders on this machine.

---

## 1. One-time setup (needs internet ONLY the first time, to install software)

You need software installed on the computer. If this computer already has no
internet at all, install these using offline installers copied in from a USB
drive (all have official offline installers).

1. **Python 3.10+** -- https://www.python.org/downloads/
   During install on Windows, tick "Add Python to PATH".

2. **Tesseract OCR** (reads text out of scanned PDFs)
   - Windows: https://github.com/UB-Mannheim/tesseract/wiki (installer)
   - Linux: `sudo apt install tesseract-ocr`
   - Mac: `brew install tesseract`

3. **LibreOffice** (used only to convert the generated .docx to .pdf; free & open source)
   - https://www.libreoffice.org/download/download/
   - If you skip this, the app still generates the `.docx`; you can open
     that in Word and use "Save As PDF" instead.

4. **Ollama** (runs a local AI model on this computer -- this is what lets the
   app actually *read and understand* your 40-page Minutes document, answer
   questions about it, and auto-fill fields with real reading comprehension
   instead of just pattern-matching). Optional, but strongly recommended.
   - Download: https://ollama.com/download (Windows/Mac/Linux installers)
   - After installing, open a terminal/command prompt and run, once:
     ```
     ollama pull nomic-embed-text
     ollama pull llama3.1:8b
     ```
     This downloads ~5GB total, one time. After that, Ollama runs completely
     offline forever -- it's a background service on this computer, nothing
     is sent anywhere.
   - If the target PC struggles with `llama3.1:8b` (needs ~5GB RAM free),
     use the smaller `llama3.2:3b` instead: `ollama pull llama3.2:3b`, then
     change `CHAT_MODEL` at the top of `ai/ollama_client.py` to `"llama3.2:3b"`.
   - **Without Ollama**, the app still works fully -- it falls back to
     regex/pattern-matching extraction (extraction/parse_fields.py), and the
     "Ask about these documents" chat box on the review screen is disabled.
     You'll see a banner on the home page if Ollama isn't detected.

After installing Tesseract, if Windows can't find it automatically, note the
install path (usually `C:\Program Files\Tesseract-OCR\tesseract.exe`) and set
it in `extraction/ocr.py` by adding near the top:
```python
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
```

## 2. Running the app

**Windows:** double-click `run_windows.bat`
**Linux / Mac:** open a terminal in this folder and run:
```bash
chmod +x run_linux_mac.sh
./run_linux_mac.sh
```

The first run downloads the Python packages listed in `requirements.txt`
(needs internet once). Every run after that works fully offline.

Once it says `Starting the app...`, open your browser and go to:
```
http://127.0.0.1:5000
```

To stop the app, go back to the terminal/command window and press `Ctrl+C`.

## 3. Using it

1. Click **+ New ES**, pick the institute part (CSIR / DST / MoES), upload
   your Minutes / PO / Invoice PDFs (any can be skipped and filled manually).
2. If Ollama is running, the app OCRs the PDFs, indexes every page for
   search, and asks the local AI to read the relevant parts and pre-fill the
   review form -- for long Minutes documents (30-40+ pages), it searches for
   the specific publisher/invoice's agenda item rather than reading the
   whole document at once. If Ollama isn't running, the same form is
   pre-filled by pattern-matching instead (less accurate, but works offline
   with zero extra setup).
3. **Check every field** either way -- neither method is 100% accurate on
   scanned documents. Anything the system wasn't confident about is flagged
   at the top of the review screen.
4. Use the **"Ask about these documents"** box on the review screen to ask
   free-form questions -- e.g. "which labs want this subscription" or "what
   was last year's amount for this publisher" -- and get an answer grounded
   in the actual document text, with the page number it came from. This only
   works when Ollama is running.
5. Fill in / correct the per-institute lab counts, amounts, and budget heads.
6. Click **Generate**. You'll get both a `.docx` (to make further edits) and
   a `.pdf` (ready to print on your legal-size note-sheet paper).
7. Every case is saved automatically -- see **History** to reopen, re-edit,
   or re-download any past ES.

## 4. How the AI reads a 40-page Minutes document (not just the first page)

A 40-page Minutes document usually covers many different publisher
decisions, so the app doesn't dump the whole thing into the AI's context at
once (that leads to it blending different items together). Instead:

1. `ai/indexer.py` splits the OCR'd text by page, and further by numbered
   agenda item ("Sr. No. XIV: Grammarly Subscription...") where present, so
   each chunk covers one decision.
2. Each chunk is turned into a vector (embedding) by the local
   `nomic-embed-text` model and stored in the SQLite database.
3. When extracting fields or answering a question, the app embeds the
   question/publisher name and finds the handful of chunks that are
   actually relevant (cosine similarity search) -- typically 4-8 out of
   what might be 60+ chunks in a 40-page document.
4. Only those relevant chunks are sent to `llama3.1:8b` to read and answer
   from -- keeping answers grounded and fast, and letting the model focus on
   the one decision that matters instead of getting lost in 40 pages.

This is a standard technique called RAG (retrieval-augmented generation).
It's implemented in `ai/indexer.py`, `ai/retrieval.py`, and `ai/qa.py`.

## 5. Customizing institute-specific wording (CSIR / DST / MoES)

Open `config/institutes.json` in any text editor. This file holds, per
institute:
- office/approval titles and signatory blocks
- the standard NKRC Negotiation Committee clauses
- the "separate processing" footnote wording
- the ES-number pattern and budget-head prefix

**CSIR's fields are pre-filled** from your sample document. **DST and MoES
have placeholder text marked `EDIT ME:`** -- please fill those in with your
institute's actual standard wording once (this is a one-time setup step; the
app does not know your internal DST/MoES approval chain and office titles,
so I've left them explicit rather than guessing at official wording).
Nothing else about the code needs to change to update these.

## 6. Project structure

```
app.py                     Flask app / all web routes
config/institutes.json     Editable institute-specific data & legal clauses
database/db.py             SQLite storage (data/nkrc_es.db is created on first run)
extraction/ocr.py          PDF -> text (native text layer, or Tesseract OCR fallback)
extraction/parse_fields.py Regex/heuristic extraction (fallback when Ollama isn't running)
ai/ollama_client.py        HTTP client for the local Ollama server (embeddings + chat)
ai/indexer.py               Chunks OCR'd pages (page + agenda-item aware) for search
ai/retrieval.py             Cosine-similarity search over stored chunk embeddings
ai/qa.py                    Q&A and AI-driven structured field extraction (RAG)
generator/docx_generator.py   Builds the ES .docx from reviewed data
generator/num_to_words.py     Amount-in-words (Indian Lakh/Crore for INR, standard for USD)
generator/pdf_converter.py    .docx -> .pdf via local LibreOffice
templates/, static/        Web UI (upload / review / result / history pages)
uploads/                   Your uploaded source PDFs, per case
outputs/                   Generated .docx / .pdf files
data/nkrc_es.db            The local database (created on first run) -- also stores
                            indexed document chunks and chat history for Q&A
```

## 7. Notes on the extraction methods

Your source documents are scanned PDFs, so extraction is heuristic
(pattern-matching), not perfect NLP. It looks for things like "M/s ...",
"Invoice No.", dates near "Invoice Date", "CSIR- 42+1 ... 44,100.00", GST %,
and exchange rate patterns. It is intentionally conservative: if it isn't
confident about a field, it leaves it blank and flags it for you, rather
than guessing and silently getting it wrong. As you feed it more real
documents, you (or Claude, if you ask again) can extend the patterns in
`extraction/parse_fields.py` to catch more layouts specific to your vendors.

## 8. Backing up

Everything that matters is inside this one folder: `data/nkrc_es.db`
(all case records) plus `uploads/` and `outputs/`. Copy the whole project
folder to back it up or move it to another computer.
