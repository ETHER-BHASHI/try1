"""
Converts the generated .docx to .pdf using a local LibreOffice install
(soffice --headless). This runs entirely offline -- no internet call is made.

Requires LibreOffice to be installed on the machine running this app.
On most Indian govt office PCs this is already present; if not, it's a
one-time offline installer (LibreOffice is free/open-source).
"""
import subprocess
import os
import shutil


def is_libreoffice_available():
    return shutil.which("soffice") is not None


def convert_docx_to_pdf(docx_path, output_dir=None):
    if not is_libreoffice_available():
        raise RuntimeError(
            "LibreOffice ('soffice') was not found on this computer. "
            "Install LibreOffice (offline installer) to enable PDF export, "
            "or open the generated .docx in Word and use 'Save as PDF'."
        )

    output_dir = output_dir or os.path.dirname(docx_path)
    os.makedirs(output_dir, exist_ok=True)

    result = subprocess.run(
        ["soffice", "--headless", "--convert-to", "pdf", "--outdir", output_dir, docx_path],
        capture_output=True, text=True, timeout=120
    )
    if result.returncode != 0:
        raise RuntimeError(f"LibreOffice conversion failed: {result.stderr}")

    pdf_path = os.path.join(output_dir, os.path.splitext(os.path.basename(docx_path))[0] + ".pdf")
    if not os.path.exists(pdf_path):
        raise RuntimeError("PDF conversion appeared to succeed but output file was not found.")
    return pdf_path
