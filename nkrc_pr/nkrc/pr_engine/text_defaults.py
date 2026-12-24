"""Default wording of every PR page.

Each generated script (es/<year>/<publisher>_PR_<part>.py) carries its own copy of
this dictionary under the name TEXT, so you can edit the wording of one PR without
touching any other.  Edit THIS file to change the default wording for future PRs.

Templates use {placeholders} and ReportLab mini-markup (<b>, <i>, <u>, <strike>, <br/>).
Placeholders are filled with XML-escaped values.  Available placeholders:

  file_no  om_no  exempt_no  pr_date  year  fy  fy_long  part  part_label  inst_desc
  budget_head  head_desc  project_code  project_title  publisher_name  beneficiary
  publisher_address  invoice_number  invoice_date  subscription_period  agreement_period
  ccy  fx  forex_date  gst_rate  pay_ccy  pay_through  lab_no
  main_fc gst_fc total_fc  main_inr gst_inr total_inr  total_inr_rounded      (formatted numbers)
  total_fc_label  main_fc_label  gst_fc_label  total_inr_rounded_label           (with currency code)
  total_fc_words  main_fc_words  gst_fc_words  total_inr_words  total_inr_rounded_words
  pay_label  pay_words  bill_label  bill_words  voucher_label  voucher_words  bill_admit_label
  seller_address  fx_bank_name_upper  fx_bank_branch_upper
  applicant_name applicant_address ie_code bank_account_no pan imported_goods place
  fx_bank_name fx_bank_manager fx_bank_branch fx_bank_city
  a2_applicant_name a2_nationality a2_address
  scientist_name scientist_desig coordinator_name coordinator_desig coordinator_title
  bh_csir bh_dst bh_moes   (budget heads of the three parts)
  strike_other             (the 'P-90807 for DST ... ' clause that is struck out in the Bill)
"""

TEXT = {
    # ------------------------------------------------------------------ headings used on every page
    "dird_line": "Digital Information Resources Division",
    "nkrc_line": "National Knowledge Resource Consortium (NKRC)",
    "most_urgent": "Most Urgent",

    # ------------------------------------------------------------------ 1. forwarding note
    "note_no": "No. {file_no}",
    "note_date": "Dated: {pr_date}",
    "note_subject": "Subject: NKRC-Payment: {publisher_name} for {year}",
    "note_part": "{part} PART",
    "note_body": "Placed below the file to process the payment of following publisher(s) for the year {year} during FY {fy}",
    "note_publisher": "1. <b>{publisher_name}</b>",
    "note_payment": "The payment has to be made to {beneficiary} in {pay_ccy} currency. The file contains all relevant papers.",
    "note_agreement": "Subscription period: {agreement_period}",
    "note_head_pme": "Head, PME",
    "note_ddo": "DDO",
    "note_cofa": "CoFA/F&amp;AO",

    # ------------------------------------------------------------------ 2. office memorandum
    "om_no": "No. {om_no}",
    "om_date": "Dated: {pr_date}",
    "om_title": "OFFICE MEMORANDUM",
    "om_para_foreign": (
        "Director, CSIR-NIScPR has been pleased to accord approval to sanction the expenditure of "
        "<b>{total_fc_label}</b> ( {total_fc_words}) equivalent to <b>₹ {total_inr}</b> ({total_inr_words}) "
        "towards the payment for access of e-contents to National Knowledge Resource Consortium for "
        "<b>{part_label}</b> for the Subscription Period as mentioned below. The expenditure shall be met from "
        "<b>{budget_head}</b> ({head_desc}) under project titled {project_title} ({project_code}) for "
        "{inst_desc} during the financial year {fy_long} for the following publisher(s):"),
    "om_para_inr": (
        "Director, CSIR-NIScPR has been pleased to accord approval to sanction the expenditure of "
        "<b>₹ {total_inr}</b> ({total_inr_words}) "
        "towards the payment for access of e-contents to National Knowledge Resource Consortium for "
        "<b>{part_label}</b> for the Subscription Period as mentioned below. The expenditure shall be met from "
        "<b>{budget_head}</b> ({head_desc}) under project titled {project_title} ({project_code}) for "
        "{inst_desc} during the financial year {fy_long} for the following publisher(s):"),
    "om_other_parts_note": ("# {other_label} Fund ({other_bh}) for the subscription of e-Resources for the year {year} "
                            "is awaited, the payment of {other_label} part will be processed separately."),
    "om_plan_title": "Payment Plan for {part_label}",
    "om_foot_rcm": '* GST to be paid directly to the Indian Tax Authority under "Reverse Charge Mechanism"',
    "om_foot_reimburse_1": ("* * The GST amount has already been paid by {beneficiary} to the Indian Tax Authority, "
                            "Govt. of India it has to be reimbursed to {beneficiary} - GST payment proof enclosed."),
    "om_foot_reimburse_2": ("** Exchange rate used by {beneficiary} for e-Invoice and FOREX Rate details dated "
                            "{forex_date} SBI Bank enclosed."),
    "om_pay_1": ("1.The payment of <b>{pay_label}</b> only has to be made to <b>{beneficiary}</b> through "
                 "<u><b>{pay_through}</b></u> at following details;"),
    "om_pay_2_rcm": ('2.The payment of <b>{gst_fc_label}</b> only as GST has to be made to the '
                     '<b>Indian Tax Authority</b> in Indian Rs. under "Reverse Charge Mechanism".'),

    # ------------------------------------------------------------------ 3. letter to the bank (foreign only)
    "ex_no": "No. {exempt_no}",
    "ex_date": "Date: {pr_date}",
    "ex_to": "{fx_bank_manager}<br/>{fx_bank_name}<br/>{fx_bank_branch}<br/>{fx_bank_city}",
    "ex_salutation": "Sir/Madam,",
    "ex_reg": "<u>Reg: Exemption to CSIR under Section 35(1)(ii) of the Income Tax Act 1961</u>",
    "ex_body_1": ("I/We hereby enclose a copy of GoI, Ministry of Finance, Dept. of Revenue (CBDT) notification dated "
                  "30.09.2011, regarding exemption to CSIR under 35(1) (ii) of the Income Tax Act 1961 for information "
                  "and necessary action at your end."),
    "ex_body_2": ("I/We request you to release Foreign Exchange for the total payment of <b>{total_fc_label}</b> "
                  "to the beneficiaries as per particulars below:"),
    "ex_lbl_amount": "Amount (in Foreign Currency)",
    "ex_lbl_words": "Amount (in Words)",
    "ex_lbl_mode": "Mode of Remittance",
    "ex_lbl_source": "Source",
    "ex_lbl_remarks": "Remarks",
    "ex_mode_value": "FXDD/FXTT/Wire Transfer",
    "ex_source_value": "Direct Bank Debit",
    "ex_remarks_1": "Payment in {ccy}",
    "ex_remarks_2": "Payment in Indian Rs.",
    "ex_ben2": "Indian Tax Authority for GST Payment",
    "ex_sign_1": "Controller of Administration/AO/SO(G)",
    "ex_sign_2": "CoFA/F&amp;AO/SO(F&amp;A)",
    "ex_place": "Place : {place}",
    "ex_date_line": "Date : {pr_date}",

    # ------------------------------------------------------------------ 4. Annexure I (RBI circular FX/23/2015)
    "an1_title": "ANNEXURE I",
    "an1_sub": "(CIRCULAR NO. FX/23/2015 Dt. 13.02.2015)",
    "an1_rows": [
        ["NAME OF THE APPLICANT", "{applicant_name}"],
        ["ADDRESS", "{applicant_address}"],
        ["IE CODE", "{ie_code}"],
        ["ACCOUNT NO.", "{bank_account_no}"],
        ["PAN NO.", "{pan}"],
        ["DESCRIPTION OF IMPORTED GOODS", "{imported_goods}"],
        ["PROFORMA INVOICE NO.", "{invoice_number}, Dt. {invoice_date}"],
        ["OVERSEAS SELLER", "{beneficiary}"],
        ["ADDRESS", "{seller_address}"],
        ["PAYMENT MADE FOR", "ADVANCE/ SIGHT/ USANCE/ BILL UNDER LC"],
        ["SIGHT/USANCE/BILL UNDER LC - BANK REFERENCE", "Not applicable"],
        ["IF ADVANCE PAYMENT WHAT % OF PROFORMA INVOICE", "Not applicable"],
        ["FOREIGN CURRENCY", "{ccy}"],
        ["AMOUNT", "{main_fc_label} ( {main_fc_words} )"],
        ["WHETHER 15CA/CB SUBMITTED", "YES / NO  Not applicable"],
        ["IF NO, DECLARATION AS PER CIR 715/14 SUBMITTED", "Not applicable"],
    ],
    "an1_payment_title": "PAYMENT DETAILS",
    "an1_request": "We request you to make payment as per the above details:",
    "an1_place": "PLACE : {place}",
    "an1_date": "DATE : {pr_date}",
    "an1_sign_1": "Coordinator, NKRC",
    "an1_sign_2": "Sr CoA/CoA/AO/SO(G)",
    "an1_sign_3": "CoFA/F&amp;AO/SO(F&amp;A)<br/>Counter Signature",
    "an1_branch_title": "FOR BRANCH USE",
    "an1_branch_rows": ["REPORTING NO.", "RATE", "INR AMOUNT", "IBA NO. AND DATE"],
    "an1_forwarded": "Forwarded to FD, ............................/............................ branch for making payment as above.",
    "an1_authorized": "Authorized Signatory",

    # ------------------------------------------------------------------ 5. Annexure-1 declaration cum undertaking (bank)
    "dec_title": "ANNEXURE - 1",
    "dec_sub": "DECLARATION CUM UNDERTAKING",
    "dec_from": "FROM:<br/>CSIR-NIScPR<br/>DR. KS KRISHNAN MARG,<br/>PUSA ROAD, NEW DELHI-110012",
    "dec_to": "To,<br/>The Senior Manager/Manager,<br/>{fx_bank_name_upper}<br/>{fx_bank_branch_upper}<br/>NEW DELHI - 110012",
    "dec_subject": "<u>Sub: Declaration under section 10(5), chapter iii of the Foreign Exchange Management Act, 1999</u>",
    "dec_paras": [
        ("I hereby declare that the transaction, the details of which are specifically mentioned in the schedule "
         "hereunder, does not involve, and is not designed for the purpose of any contravention or evasion of the "
         "provision of the Foreign Exchange Management Act 1999 or any rule, regulation, notification, direction, "
         "or order made there under."),
        ("I/We further agree to give you all such information/particulars as may be required by you and called for by "
         "you to determine whether transaction contravenes any of the provision of the foreign exchange management "
         "act or any other rule, regulation, notification, or order made there under."),
        ("I/We hereby declare that all the information/particulars given by us are true and correct to the best of "
         "my/our knowledge and information."),
        ("I/We also understand and agree that if I/We refuse to comply with such requirement or make only "
         "unsatisfactory compliance therewith, the bank is always at liberty to refuse in writing to undertake the "
         "transaction and shall if it has reason to believe that any contravention/evasion is contemplated by me/us "
         "report the matter to Reserve Bank of India."),
        ("*I/We further declare that the undersigned have the authority to give this declaration and undertaking on "
         "behalf of the firm/company."),
    ],
    "dec_nature": "Nature of transaction: {imported_goods}",
    "dec_fc": "FC amount: <b>{main_fc_label}</b> ({main_fc_words} )",
    "dec_sign_1": "Coordinator, NKRC",
    "dec_sign_2": "Sr CoA/CoA/AO/SO(G)",
    "dec_sign_3": "CoFA/F&amp;AO/SO(F&amp;A)<br/>Counter Signature",
    "dec_place": "Place : {place}",
    "dec_date": "Date : {pr_date}",

    # ------------------------------------------------------------------ 6. voucher
    "v_cash_code": ("CASH CODE {project_code} - {bh_csir} (CSIR) for CSIR Labs &amp; {bh_dst} (DST) for DST, "
                    "and {bh_moes} (MoES) for MoES"),
    "v_class_code": ("CLASSIFICATION CODE :<br/>{project_code} - {bh_csir} (CSIR) for CSIR Labs,<br/>"
                     "&amp; {bh_dst} (DST) for DST,<br/>and {bh_moes} (MoES) for MoES"),
    "v_class_ref": "(Ref: Book of classification code)",
    "v_decision_unit": "DECISION UNIT NO.",
    "v_project": ("PROJECT NO. CSIR NKRC {project_code} - {bh_csir}(CSIR), {bh_dst} (DST) &amp; {bh_moes} (MoES)"),
    "v_id_no": "ID NO. .........................",
    "v_id_sub": "(National Knowledge Resource Consortium)",
    "v_nature": "NATURE OF EXPENDITURE: <b>Payment for e-Access to National Knowledge Resource Consortium</b>",
    "v_nature_code": "NATURE CODE",
    "v_particulars": "PARTICULARS Payment against Invoice to <b>{publisher_name}</b>",
    "v_amount": "AMOUNT <b>{voucher_label} ({voucher_words})</b>",
    "v_ddo": "DDO",
    "v_accounts_title": "<u>TO BE FILLED IN BY ACCOUNTS SECTION</u>",
    "v_footer": ["DEALING ASSISTANT", "S.O.(F&amp;A)", "CoFA/F&amp;AO"],

    # ------------------------------------------------------------------ 7. bill
    "bill_no": "No. {file_no}",
    "bill_date": "Date: {pr_date}",
    "bill_title": "<u>BILL</u> (National Knowledge Resource Consortium)",
    "bill_towards": ("Towards the cost of access to e-contents of foreign publishers to National Knowledge Resource "
                     "Consortium from <b>{beneficiary}</b>"),
    "bill_foot_rcm": '* GST to be paid directly to the Indian Tax Authority under "Reverse Charge Mechanism"',
    "bill_foot_reimburse": ("* The GST amount has already been paid by {beneficiary} to the Indian Tax Authority, "
                            "Govt. of India it has to be reimbursed to {beneficiary} - GST payment proof enclosed."),
    "bill_procured": ("The e-access invoiced above is to be procured under the head <b>{budget_head}</b> ({head_desc}) "
                      "under project titled {project_title} (<b>{project_code}</b>) for {inst_desc}, "
                      "{strike_other}(National Knowledge Resource Consortium)."),
    "bill_certified": "Certified that the invoice is in order for payment of <b>{bill_label} {part_label}</b>",
    "bill_certified_words": "<b>({bill_words} ) {part_label}</b>",
    "bill_debit": "The amount may please be debited to the budget head mentioned above and the expenditure is covered under sanction.",
    "bill_encl": ("Encl: Sanction O.M. No: {om_no} dated {pr_date} for <b>{total_fc_label}</b> equivalent to "
                  "<b>₹ {total_inr_rounded}</b>"),
    "bill_cofa": "CoFA/F&amp;AO",

    # ------------------------------------------------------------------ 8. Form-1 declaration (FEMA 10(5))
    "f1_title": "Form-1",
    "f1_heading": "DECLARATION-cum-UNDERTAKING",
    "f1_sub": "[ Under Section 10(5), Chapter III of The Foreign Exchange Management Act, 1999 ]",
    "f1_paras": [
        ("I/We hereby declare that the transaction the details of which are specifically mentioned in the Schedule "
         "hereunder does not involve, and is not designed for the purpose of any contravention or evasion of the "
         "provisions of the aforesaid Act or of any rule, regulation, notification, direction or order made there under."),
        ("I/We hereby agree and undertake to give such information/documents as will reasonably satisfy you about this "
         "transaction in terms of the above declaration."),
        ("I/We also understand that if I/We refuse to comply with any such requirement or make only unsatisfactory "
         "compliance therewith, the Bank shall refuse in writing to undertake the transaction and shall if it has reason "
         "to believe that any contravention/evasion is contemplated by me/us report the matter to Reserve Bank of India."),
        ("* I/We further declare that the undersigned has/have the authority to give this declaration and undertaking "
         "on behalf of the firm/company."),
    ],
    "f1_place": "Place:- {place}",
    "f1_sign_title": "Signature of the Applicant for<br/>Foreign Exchange",
    "f1_sign_name": ("Name &amp; Address of Applicant<br/>{coordinator_name}<br/>Coordinator, NKRC<br/>CSIR-NIScPR"),
    "f1_date": "Date: {pr_date}",
    "f1_applicable": "Applicable when the declaration/undertaking is signed on behalf of the firm/company",
    "f1_schedule": "SCHEDULE",
    "f1_schedule_text": "All foreign exchange transactions as may be entrusted by us to the Bank from time to time.",
    "f1_office": "For Office Use",
    "f1_note": "<u>NOTE:</u> (Details of information/documentary evidence to be verified/recorded separately for each transaction).",

    # ------------------------------------------------------------------ 9. bill certification page
    "bc_certified": "Certified that the bill is in order of the agreed upon price, terms, and conditions. It may be processed for payment.",
    "bc_admit_foreign": "Bill may be admitted for <b>{main_fc_label} + applicable GST</b> as mentioned below;",
    "bc_admit_inr": "Bill may be admitted for <b>{bill_admit_label} including GST</b> as mentioned below;",
    "bc_debit": ("Expenditure debitable to budget head: <b>{budget_head}</b> ({head_desc}) under project titled "
                 "{project_title} (<b>{project_code}</b>) for {inst_desc}."),
    "bc_ddo": "DDO",

    # ------------------------------------------------------------------ 10. Form A2 (RBI) - two pages
    "a2_no": "No.{file_no}",
    "a2_title": "FORM A2",
    "a2_sub": "(For payments other than imports and remittance covering intermediary trade)",
    "a2_app": "Application for Remittance Abroad",
    "a2_right": [
        "AD Code No......................................",
        "Form No..........................................",
        "<font size='6.5'><i>(To be filled by the Authorized dealer)</i></font>",
        "Serial No.........................................",
        "<font size='6.5'><i>(For use of Reserve Bank of India)</i></font>",
        "Currency.................Amount...................",
        "Equivalent to Rs.................................",
        "<font size='6.5'><i>(To be filled by the Authorized dealer)</i></font>",
    ],
    "a2_wish": "I/ We wish to purchase <b>{main_fc_label} ({main_fc_words})</b>",
    "a2_wish_sub": "(Name of currency and amount in words)",
    "a2_through": "through .......... <b>{fx_bank_name}, {fx_bank_branch}, {fx_bank_city}</b> ..............",
    "a2_through_sub": "(Name and address of the Authorised dealer)",
    "a2_payto": "for payment to <b>{beneficiary},</b>",
    "a2_payto_sub": "(Name and address of the beneficiary)",
    "a2_credit": "by remitting the amount/by credit to the account of ___________________________________________________________",
    "a2_credit_sub": "(Full title of the account &amp; country of non-resident bank and name of AD with whom account is maintained)",
    "a2_purpose": "for the purpose indicated below :",
    "a2_tick": "(Remitter should put a tick (<font name='Tick'>✓</font>) against an appropriate purpose code. In case of doubt/ difficulty, consult your banker.)",
    "a2_footnote": "* Please give full details",
    "a2_decl_1": ("I/We hereby declare that the statements made by me/us on this form are true and that I/we have not applied "
                  "for an authorisation through any other bank."),
    "a2_decl_2": ("I/We declare and understand that the foreign exchange to be acquired/payment to be made by me/us pursuant "
                  "to this application shall be used/made by me/us only for the purpose for which it is acquired/to be made "
                  "and that the conditions subject to which the exchange/permission is granted will be complied with."),
    "a2_travel_1": ("I/We desire to travel to-------------------------------via-------------------------------for the purpose of"
                    "-------------------------------Passage has been booked through:"),
    "a2_travel_sub": "(Name of airline/shipping co. or passage agent)",
    "a2_travel_2": ("The date of departure is -------------------------------------------- The exchange is required in the form of"),
    "a2_forms_head": ["", "Currency", "Amount"],
    "a2_forms_rows": ["Notes &amp; Coins", "Tr. Cheques", "Drafts", "Letter or Credit", "Total"],
    "a2_applicant": ("Name of Applicant(s) <b>{a2_applicant_name}</b> &nbsp;&nbsp;&nbsp;&nbsp;&nbsp; "
                     "Nationality of Applicant(s) <b>{a2_nationality}</b>"),
    "a2_address": "Address of applicant(s) <b>{a2_address}</b>",
    "a2_date": "Date: {pr_date}",
    "a2_signature": "Signature of Applicant(s)/ Authorised Official",
    "a2_ad_title": "(Space for comments of the Authorised Dealers)",
    "a2_ad_1": ("While forwarding the application to Reserve Bank of India for approval, reference to EXM Cell Circular "
                "in terms of which the reference is made should invariably be cited."),
    "a2_ad_2": ("Approval for similar remittances was obtained from the Reserve Bank of India vide Permit No."
                "................................dated................"),
    "a2_stamp": "(Stamp and Signature of Authorised Official)",
    "a2_name_desig": "Name &amp; Designation",
    "a2_name_addr": "Name &amp; Address of Authorised Dealer",
    "a2_date_dots": "Date:.................................",
    "a2_cert_title": "Certificate to be furnished by Authorised Dealers(Applicant's Banker)",
    "a2_cert_hereby": "We hereby certify that",
    "a2_cert_a": ("A. the remittance has been made<br/>"
                  "In terms of authority delegated to authorised dealers vide paragraph ------------------------------ of the "
                  "Exchange Control Manual and/or A.D. Circular No. ------------------------------ dated -----------------<br/>"
                  "In terms of Reserve Bank Permit No. ------------------------------ dated -----------------"),
    "a2_cert_or": "OR",
    "a2_cert_b": "B. All the Exchange Control Regulations applicable to the remittance have been complied with.",
    "a2_cert_c": "C. Documentary evidence in support of the payment has been verified.",
    "a2_cert_d": "D. Payment to the beneficiary has been/will be made through-----------------------------------------------",
    "a2_cert_d_sub": "(Name and address of the designated bank in ACU member country)",
}
