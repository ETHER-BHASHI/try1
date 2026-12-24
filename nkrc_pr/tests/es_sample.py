"""The two tables of the ASTM ES (NKRC/08(14)/CSIR/2026/ES) in the format the AI returns them."""
def c(t, rs=1, cs=1):
    return {"text": t, "rowspan": rs, "colspan": cs}

ASTM_AI = {
    "main_table": {"rows": [
        [c("S No."), c("Name of the Publisher(s)"), c("Invoice No. &\nDate"), c("Subscription\nPeriod"), c("No. of Instt."),
         c("Amount USD\n(without GST)"), c("Budget Head")],
        [c("1", 3), c("M/S BSB Edge\n- ASTM SEDL", 3), c("9861566\n30.06.2026", 3), c("01.01.2026\nto\n31.12.2026", 2),
         c("CSIR-19"), c("1,91,991.01"), c("CRA002601\n\nP-07108")],
        [c("DST-2 #"), c("20,209.58"), c("P-90807 (DST)", 2)],
        [c("17.06.2026\nto\n16.06.2027"), c("DST-1 #"), c("10,104.79")],
        [c("TOTAL", 1, 5), c("2,22,305.38"), c("")],
    ]},
    "main_note": "# DST Fund (P-90807) for the subscription of e-Resources for the year 2026 yet to be received, the payment of DST part will be processed separately.",
    "plans": [{"title": "Payment Plan for CSIR Part", "part": "CSIR", "rows": [
        [c("S No."), c("No. of Instt."), c(""), c("Amount USD"), c("Amount (₹) @\nRs. 99/- per USD"), c("Payment to"), c("Budget Head")],
        [c("1", 2), c("CSIR-19", 2), c("Main"), c("1,91,991.01"), c("1,90,07,109.99"), c("M/S BSB Edge\n- ASTM SEDL"), c("CRA002601\n\nP-07108", 2)],
        [c("*GST @ 18%"), c("34,558.38"), c("34,21,279.80"), c("Indian Tax\nAuthority")],
        [c("TOTAL", 1, 3), c("2,26,549.39"), c("2,24,28,389.79"), c(""), c("")],
    ], "note": "* GST to be paid directly to the Indian Tax Authority under the 'Reverse Charge Mechanism'."}],
}
