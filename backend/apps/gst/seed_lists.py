"""
What the dropdowns of GST begin with: one row for each entry, in the order of the screen (GstListItem). The only place of the
GST code where the entries of a list are written down; after the first time they are changed in the table, not here.

list_code -> (where it is from, entries). An entry is (text, what is stored and sent), and where it holds for a time only
(text, stored, from, to). Where it is from: S seen on a screen, V seen in a video, L from the rules or the portal,
A provisional, to be asked (Stage 7G brief, marks).
"""
import datetime as dt

D = dt.date
START = D(2017, 7, 1)
YES_NO, NO_YES = [("Yes", "yes"), ("No", "no")], [("No", "no"), ("Yes", "yes")]
ALL, NONE = "[Select All]", "[Select None]"
MERGED = D(2020, 1, 26)  # until this day Daman and Diu was a territory of its own
NEW_RATES = D(2025, 9, 22)

LISTS = {
    # ------------------------------------------------ home page
    "DD-01": ("V", [("Regular Supplier", "REGULAR"), ("Composition Supplier", "COMPOSITION"), ("Tax Deductor", "TDS"), ("Supplier taxable at 6%", "COMPOSITION:SERVICES", START, D(2024, 3, 31))]),
    "DD-03": ("A", [("Apr-Mar", "4"), ("Jul-Mar", "7"), ("Oct-Mar", "10"), ("Jan-Mar", "1")]),
    "DD-04": ("S", [(name, str(no)) for name, no in (("April", 4), ("May", 5), ("June", 6), ("July", 7), ("August", 8), ("September", 9), ("October", 10), ("November", 11), ("December", 12), ("January", 1), ("February", 2), ("March", 3))]),
    # ------------------------------------------------ main screen
    "DD-05": ("V", NO_YES),
    "DD-06": ("V", [(ALL, "*"), (NONE, "-"), ("B2B - sales to registered persons", "B2B"), ("B2CL - sales to Inter-state Consumers ({b2cl})", "B2CL"), ("Exports", "EXP"), ("SEZ / Deemed Exports", "SEZ"),
                    ("B2C (others) - sales to Consumers excluding B2CL", "B2C"), ("Supplies through E-commerce operator", "ECO"), ("Exempt / non-taxable supplies", "NIL"), ("Credit notes / Debit notes -Regd. persons", "CDNR"),
                    ("Credit notes / Debit notes -B2CL & Exports", "CDNUR"), ("Advances received / adjusted", "ADV"), ("HSN-wise summary of outward supplies", "HSN"), ("Documents issued", "DOC")]),
    "DD-07": ("V", [(ALL, "*"), (NONE, "-"), ("B2B - Purchases from regd. persons", "INW_B2B"), ("URD - Purchases from unregistered persons", "INW_URD"), ("Import of Services", "INW_IMPS"), ("Rate-wise Outward supplies", "OUT4")]),
    "DD-08": ("V", [(ALL, "*"), (NONE, "-"), ("B2C - sales to unregistered persons", "B2C"), ("B2B - sales to registered persons", "B2B"), ("Exports - with tax payment", "EXP"), ("Supply to SEZ - with tax payment", "SEZ"), ("Deemed Exports", "DE"),
                    ("Advances", "ADV"), ("Inward supplies with reverse charge", "RCM"), ("Outward supplies - not taxable", "NON"), ("ITC", "ITC"), ("Tax payment / set-off", "TAX"), ("Demands and Refunds (Optional)", "DEM"),
                    ("Other supplies - Composition / Deemed supplies / Sent on approval (Optional)", "OTH"), ("HSN-wise summary", "HSN")]),
    "DD-09": ("S", [("B2B - sales to registered persons", "AMEND_B2B"), ("SEZ / Deemed Exports", "AMEND_SEZ"), ("B2CL - sales to Inter-state Consumers ({b2cl})", "AMEND_B2CL"), ("B2C (others) - sales to Consumers excluding B2CL", "AMEND_B2C"),
                    ("Credit notes / Debit notes -Regd. persons", "AMEND_CDNR"), ("Credit notes / Debit notes -B2CL & Exports", "AMEND_CDNUR"), ("Exports", "AMEND_EXP"), ("Advances received / adjusted", "AMEND_ADV"),
                    ("Supplies through E-commerce operator", "AMEND_ECO")]),
    # ------------------------------------------------ inside the tables
    "DD-10": ("S", [("Andaman & Nicobar Islands", "35"), ("Andhra Pradesh", "37"), ("Arunachal Pradesh", "12"), ("Assam", "18"), ("Bihar", "10"), ("Chandigarh", "04"), ("Chhattisgarh", "22"), ("Dadra and Nagar Haveli & Daman and Diu", "26"),
                    ("Daman and Diu", "25", START, MERGED), ("Delhi", "07"), ("Goa", "30"), ("Gujarat", "24"), ("Haryana", "06"), ("Himachal Pradesh", "02"), ("Jammu and Kashmir", "01"), ("Jharkhand", "20"), ("Karnataka", "29"),
                    ("Kerala", "32"), ("Ladakh", "38"), ("Lakshadweep", "31"), ("Madhya Pradesh", "23"), ("Maharashtra", "27"), ("Manipur", "14"), ("Meghalaya", "17"), ("Mizoram", "15"), ("Nagaland", "13"), ("Odisha", "21"),
                    ("Other Territory", "97"), ("Puducherry", "34"), ("Punjab", "03"), ("Rajasthan", "08"), ("Sikkim", "11"), ("Tamil Nadu", "33"), ("Telangana", "36"), ("Tripura", "16"), ("Uttar Pradesh", "09"), ("Uttarakhand", "05"),
                    ("West Bengal", "19")]),
    "DD-11": ("V", [*((r, r) for r in ("0", "0.1", "0.25", "1", "1.5", "3", "5", "6", "7.5", "12", "18", "28")), ("40", "40", NEW_RATES, None)]),
    "DD-15": ("V", NO_YES),
    "DD-16": ("V", [("Delete", "D")]),
    "DD-18": ("V", [("No", "NO"), ("Pending", "PENDING"), ("Yes", "YES")]),
    "DD-19": ("V", [("All 2B", "all_2b"), ("Revised Purchase register", "register"), ("All Books", "all_books"), ("ITC - Pending", "pending"), ("All rows", "all")]),
    "DD-20": ("L", [("Bags", "BAG"), ("Bale", "BAL"), ("Bundles", "BDL"), ("Buckles", "BKL"), ("Billion of units", "BOU"), ("Box", "BOX"), ("Bottles", "BTL"), ("Bunches", "BUN"), ("Cans", "CAN"), ("Cubic meters", "CBM"),
                    ("Cubic centimeters", "CCM"), ("Centimeters", "CMS"), ("Cartons", "CTN"), ("Dozens", "DOZ"), ("Drums", "DRM"), ("Great gross", "GGK"), ("Grammes", "GMS"), ("Gross", "GRS"), ("Gross yards", "GYD"), ("Kilograms", "KGS"),
                    ("Kilolitre", "KLR"), ("Kilometre", "KME"), ("Litres", "LTR"), ("Millilitre", "MLT"), ("Meters", "MTR"), ("Metric ton", "MTS"), ("Numbers", "NOS"), ("Others", "OTH"), ("Packs", "PAC"), ("Pieces", "PCS"), ("Pairs", "PRS"),
                    ("Quintal", "QTL"), ("Rolls", "ROL"), ("Sets", "SET"), ("Square feet", "SQF"), ("Square meters", "SQM"), ("Square yards", "SQY"), ("Tablets", "TBS"), ("Ten gross", "TGM"), ("Thousands", "THD"), ("Tonnes", "TON"),
                    ("Tubes", "TUB"), ("US gallons", "UGS"), ("Units", "UNT"), ("Yards", "YDS")]),
    "DD-21": ("L", [("Invoices for outward supply", "1"), ("Invoices for inward supply from unregistered person", "2"), ("Revised Invoice", "3"), ("Debit Note", "4"), ("Credit Note", "5"), ("Receipt voucher", "6"), ("Payment Voucher", "7"),
                    ("Refund voucher", "8")]),
    "DD-21C": ("L", [("Delivery Challan for job work", "9"), ("Delivery Challan for supply on approval", "10"), ("Delivery Challan in case of liquid gas", "11"), ("Delivery Challan in cases other than by way of supply", "12")]),
    "DD-22": ("L", [("Credit Note", "C"), ("Debit Note", "D")]),
    "DD-23": ("A", [("Regular", "R"), ("SEZ supplies with payment", "SEWP"), ("SEZ supplies without payment", "SEWOP"), ("Deemed Exports", "DE")]),
    "DD-24": ("L", [("SEZ supplies with payment", "SEWP"), ("SEZ supplies without payment", "SEWOP"), ("Deemed Exports", "DE")]),
    "DD-25": ("L", [("With payment of tax", "WPAY"), ("Without payment of tax", "WOPAY")]),
    "DD-26": ("L", [("B2CL", "B2CL"), ("Exports with payment", "EXPWP"), ("Exports without payment", "EXPWOP")]),
    "DD-27": ("L", [("Liable to collect tax u/s 52 (TCS)", "TCS"), ("Liable to pay tax u/s 9(5)", "PAYS")]),
    "DD-28": ("V", [("Exports", "EXPORT"), ("Deemed Exports", "DE"), ("To SEZ", "SEZ"), ("Nil Rated -exempt (inter-state)", "NIL:INTER"), ("Nil Rated -exempt (within state)", "NIL:INTRA"), ("Non-GST (inter-state)", "NON:INTER"),
                    ("Non-GST (within state)", "NON:INTRA"), ("Other Exempted (inter-state)", "EXM:INTER"), ("Other Exempted (within state)", "EXM:INTRA")]),
    "DD-29": ("V", [("NA", "na"), ("GSTIN", "gstin"), ("Customer Name", "name"), ("Invoice Date", "date"), ("Invoice No.", "no"), ("Invoice Value", "value"), ("Taxable value", "taxable"), ("IGST", "igst"), ("Central Tax", "cgst"),
                    ("State Tax", "sgst"), ("Cess", "cess"), ("Round off (adjust in Taxable value)", "round")]),
    # ------------------------------------------------ composition, GSTR-9, GSTR-9C
    "DD-30": ("V", NO_YES), "DD-31": ("V", NO_YES), "DD-32": ("V", NO_YES), "DD-33": ("V", [("", ""), *NO_YES]),
    **{f"DD-34{part}": ("V", NO_YES) for part in "ABCDEF"},
    "DD-34G": ("L", [("Profit and loss account", "profit"), ("Income and expenditure account", "income")]),
    "DD-34H": ("L", [("have obtained all", "all"), ("have not obtained all", "not_all")]),
    # ------------------------------------------------ settings
    **{f"DD-{no}": ("S", YES_NO) for no in (35, 36, 37, 38, 39, 40, 42, 43, 44)},
    "DD-41": ("S", [("Visible Method", "visible"), ("Hidden Method(Faster)", "hidden")]),
    "DD-45": ("S", [("Chrome", "chrome")]),
}
LISTS["DD-29P"] = ("V", [("Supplier Name" if stored == "name" else text, stored) for text, stored in LISTS["DD-29"][1]])

FEW = "CA to confirm the list"
NOTES = {
    **{("DD-11", rate): text for rate, text in {
        "0": "Nil", "0.1": "Supply to a merchant exporter. CA: first day", "0.25": "Rough precious stones", "1": "Affordable housing. CA: first day", "1.5": "Cut diamonds, job work on them. CA: first day", "3": "Gold, silver, jewellery",
        "6": "Bricks without credit. CA: first day", "7.5": "Works on housing. CA: first day", "12": f"Most goods left it on 22-09-2025. {FEW}",
        "28": f"Most goods left it on 22-09-2025, tobacco and pan masala on 01-02-2026 (Notification 19/2025-CT(Rate)). {FEW}", "40": f"Luxury and sin goods. Notification 9/2025-CT(Rate). {FEW}"}.items()},
    ("DD-10", "25"): "Merged with Dadra and Nagar Haveli on 26-01-2020",
}


def rows():
    """(list_code, sort_order, label, portal_code, valid_from, valid_to, source)"""
    for code, (source, entries) in LISTS.items():
        for order, (label, stored, *days) in enumerate(entries, 1):
            yield code, order, label, stored, *(days or (START, None)), source
