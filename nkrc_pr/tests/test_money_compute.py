"""Numbers must match the two approved sample PRs exactly."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from nkrc.compute import derive, default_financial_year
from nkrc.money import fmt_indian, amount_in_words, q0

ASTM = dict(currency_type="USD", exchange_rate="99.00", gst_rate="18", gst_treatment="RCM",
            payment_mode="WIRE", csir_amount="191991.01")
BSB = dict(currency_type="GBP", exchange_rate="129.17", gst_rate="5", gst_treatment="REIMBURSE",
           payment_mode="NEFT", csir_amount="7627.60")

def test_astm_usd():
    d = derive(ASTM, "CSIR")
    assert d["gst_fc_s"] == "34,558.38"
    assert d["total_fc_s"] == "2,26,549.39"
    assert d["main_inr_s"] == "1,90,07,109.99"
    assert d["gst_inr_s"] == "34,21,279.80"
    assert d["total_inr_s"] == "2,24,28,389.79"
    assert d["total_inr_rounded_s"] == "2,24,28,390.00"
    assert d["total_fc_words"] == "USD Two Lakh Twenty Six Thousand Five Hundred Forty Nine and Cents Thirty Nine Only"
    assert d["total_inr_words"] == "₹ Two Crore Twenty Four Lakh Twenty Eight Thousand Three Hundred Eighty Nine and Paise Seventy Nine Only"
    assert amount_in_words("191991.01", "USD") == "USD One Lakh Ninety One Thousand Nine Hundred Ninety One and Cents Zero One Only"

def test_bsb_gbp():
    d = derive(BSB, "CSIR")
    assert d["gst_fc_s"] == "381.38"
    assert d["total_fc_s"] == "8,008.98"
    assert d["main_inr_s"] == "9,85,257.09"
    assert d["gst_inr_s"] == "49,262.85"
    assert d["total_inr_s"] == "10,34,519.95"
    assert d["total_inr_rounded_s"] == "10,34,520.00"
    assert d["total_fc_words"] == "GBP Eight Thousand Eight and Penny Ninety Eight Only"

def test_misc():
    assert fmt_indian(1234567.5) == "12,34,567.50"
    assert fmt_indian(999) == "999.00"
    assert default_financial_year("2026-08-27") == "2026-27"
    assert default_financial_year("2027-02-01") == "2026-27"
    assert derive(dict(currency_type="INR", gst_rate="18", gst_treatment="REIMBURSE", csir_amount="1000"))["total_inr_s"] == "1,180.00"

if __name__ == "__main__":
    test_astm_usd(); test_bsb_gbp(); test_misc(); print("all money/compute tests passed")
