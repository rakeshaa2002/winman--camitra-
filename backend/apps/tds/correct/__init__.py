"""
Corrections of a filed return.

  base.py     a correction starts from the consolidated file (.tds) of TRACES: what the department has
  compare.py  what is different now, and which kind of correction each difference is
  file.py     the correction file: only what is different
  paper.py    "What changed", for the client

A CORRECTION FILE HAS NOT BEEN SEEN BY THE CHECKING UTILITY. The utility takes one only together with the genuine consolidated file, and there
was none to try it with. The files are built field by field from the official correction formats (tds.TdsLayout of the kind CORRECTION).
"""
