"""Paths and first-run defaults.  Everything can be moved with environment variables."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("NKRC_DATA_DIR", BASE_DIR / "data"))
DB_PATH = Path(os.environ.get("NKRC_DB", DATA_DIR / "nkrc_pr.db"))
BACKUP_DIR = DATA_DIR / "backups"
ES_ROOT = Path(os.environ.get("NKRC_ES_DIR", BASE_DIR / "es"))      # es/<year>/<publisher>_PR_csir.py
FONT_DIR = BASE_DIR / "fonts"
ASSET_DIR = Path(__file__).resolve().parent / "assets"

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")

# Stored in the `settings` table on first run; edit them later from the Settings page.
DEFAULT_SETTINGS = {
    "ollama": {
        "url": OLLAMA_URL,
        "text_model": "",          # blank = pick automatically from what is installed
        "vision_model": "",
        "timeout_seconds": 75,
        "max_scan_pages": 2,
        "scan_dpi": 110,
    },
    "org": {
        "applicant_name": "NKRC, CSIR-NIScPR, Council of Scientific & Industrial Research, New Delhi",
        "applicant_address": "Dr KS Krishnan Marg, Pusa Road, New Delhi – 110012",
        "ie_code": "Not applicable",
        "bank_account_no": "Canara Bank: SB A/C No. 110003874485",
        "pan": "AAATC2716R",
        "fx_bank_name": "Canara Bank",
        "fx_bank_manager": "The Chief Manager",
        "fx_bank_branch": "NPL Campus",
        "fx_bank_city": "New Delhi-110012",
        "imported_goods": "Subscription of online e-Journals and Databases for CSIR and DST Institutes through NKRC",
        "project_code": "CRA002601",
        "project_title": "CSIR NKRC",
        "place": "New Delhi",
        "a2_applicant_name": "MUKESH A PUND",
        "a2_nationality": "INDIAN",
        "a2_address": "National Knowledge Resource Consortium, CSIR-NIScPR, 14 Satsang Vihar Marg, New Delhi – 110067",
        "a2_purpose_code": "S605",
        "file_prefix": "NKRC/08",
    },
    "signatories": {
        "scientist_name": "Meetali Bharti", "scientist_desig": "Scientist D",
        "coordinator_name": "Mukesh A Pund", "coordinator_desig": "Scientist G",
        "coordinator_title": "Coordinator, NKRC",
    },
    "parts": {
        "CSIR": {"label": "CSIR Part", "series": "CSIR", "budget_head": "P-07108",
                 "head_desc": "Procurement/ Development of computer Software/ Database",
                 "inst_desc": "CSIR labs", "short": "csir"},
        "DST": {"label": "DST Part", "series": "DST", "budget_head": "P-90807",
                "head_desc": "Procurement/ Development of computer Software/ Database",
                "inst_desc": "DST Institutes", "short": "dst"},
        "MoES": {"label": "MoES Part", "series": "MoES", "budget_head": "P-90807",
                 "head_desc": "Procurement/ Development of computer Software/ Database",
                 "inst_desc": "MoES institutes", "short": "moes"},
    },
}

# Publishers seeded from the two sample files so the app is usable on day one.
SEED_PUBLISHERS = [
    {
        "pub_id": 14, "name": "M/s ASTM Standards + DL (SEDL)", "file_slug": "astm_sedl",
        "pay_to": "M/s ASTM International for ASTM", "address": "",
        "bank_account_name": "M/s ASTM International", "bank_account_holder": "",
        "bank_address": "Truist Bank 214 N Tyron Street Charlotte NC 28202",
        "bank_number": "1390004241750", "aba_number": "031309123", "sort_code_bic": "BRBTUS33",
        "fax_tax_info": "---", "default_currency": "USD", "default_payment_mode": "WIRE",
        "default_gst_treatment": "RCM", "default_gst_rate": 18, "default_series": "CSIR",
        "aliases": "ASTM International;ASTM SEDL;ASTM Standards",
    },
    {
        "pub_id": 48, "name": "M/s BSB EDGE Pvt. Ltd. for BS Custom Collection", "file_slug": "bsb_edge_bsi_custom",
        "pay_to": "M/s BSB EDGE Private Limited", "address": "D-44, South Extension, Part 1, New Delhi 110049",
        "bank_account_name": "M/s BSB EDGE Private Limited", "bank_account_holder": "",
        "bank_address": "HDFC Bank Limited",
        "bank_number": "50200003688378", "aba_number": "HDFC0004415", "sort_code_bic": "",
        "fax_tax_info": "", "default_currency": "GBP", "default_payment_mode": "NEFT",
        "default_gst_treatment": "REIMBURSE", "default_gst_rate": 5, "default_series": "CSIR-LL",
        "aliases": "BSB Edge Private Limited;BSB Edge;BSI Custom Collection;BS Custom Collection",
    },
]
