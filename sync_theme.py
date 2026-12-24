"""Copy theme/nkrc-dark.css into the three apps (run after editing the theme):  python sync_theme.py"""
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "theme" / "nkrc-dark.css"
for dest in (HERE / "hub" / "static", HERE / "nkrc_es_system" / "static", HERE / "nkrc_pr" / "nkrc" / "web" / "static"):
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SRC, dest / "nkrc-dark.css")
    print("copied to", dest.relative_to(HERE))
