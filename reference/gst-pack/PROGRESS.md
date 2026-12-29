# Stage 7G: progress

The job: `STAGE-7G-PROMPT.txt` in this folder (28-12-2026). The work was done in a copy and installed here only after the tests passed.
How the screens are made is in the README, section "The format of the GST screens (Stage 7G)".

| Part | State | Tests |
|---|---|---|
| A main monthly screen | done, opened in the browser | `test_gst_stage7g_screen.py` |
| B one window for every table | done, opened in the browser | `_tables.py`, `_purchases.py` |
| C, D lists | done; every list opened in the browser; all of them are in the settings table (`/admin/gst/gstlistitem/`) | `_lists.py`, `_tables.py` |
| E GSTR-3B | done, opened in the browser | `_tables.py` |
| F GSTR-1, GSTR-1A, IFF | done, opened in the browser | `_tables.py` |
| G purchases, footnotes | done, opened in the browser | `_purchases.py`, `_screen.py` |
| H home page, CMP-08, GSTR-4, annual screen, GSTR-9, GSTR-9C | done, opened in the browser | `_annual.py` |
| I menus | done; every menu opened at 1366 x 768 and 1920 x 1080 | `_screen.py` |
| J settings | done, opened in the browser as preparer and as reviewer | `_tables.py`, `_annual.py` |
| L tests | L1 to L17 done; L2, L7, L15 and L17 in the browser. H10 of Stage 6G is replaced by L4 and L5 | |

## Not seen in any recording (Part K): built as written, editable, to be confirmed with a recording
- DD-03 quarterly return period; DD-23 supply type of notes received; the download icon of GSTR-3B; the closed submenus of Online; "Others" in the settings; the menus File, View, Reports and Help.
- DD-20, 21, 22, 24, 25, 26 and 27 come from the GST portal, not from a Winman screen.
- The Forms menu of FY 2026-27: it is the one of FY 2024-25 with the IMS entry.
- The tables F4, F6, F7, F8 and F9: their columns are not from a Winman screen.

## For a Chartered Accountant
- DD-11: which rates are in force now (12 and 28 after 22-09-2025 give a warning, they are not refused).
- DD-20: the unit codes against the portal's current master.
- DD-17: the time limit for amendments (30 November after the year).
- Table 14, supplies through an operator, where the client is the operator.

## Waiting for a GSP agreement
Upload, filing, downloads and the settings DD-41 and DD-42. Until then these entries open the portal's page or work from a file, and say so.
