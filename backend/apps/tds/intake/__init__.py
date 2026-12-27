"""
Getting data in: a workbook of our own, the firm's own Excel, return files (.txt, .fvu, .tds), and challans from the bank.

    upload -> staging -> review -> save, and back again (undo)

  columns.py      what each column is called, and how a cell is understood: the same for the way out and the way in
  book.py         the workbook: blank, with the data, data only; and the file back with its wrong cells in red
  textfile.py     the official file formats, by the layouts of the format (tds.TdsLayout)
  own.py          any other Excel: which of its columns is what
  paid.py         challan receipts and lists of payments
  salary_book.py  the salary of the employees
  run.py          what an import does. The review is the same run, taken back at its end
  undo.py         what it changed, and how to take it back
  jobs.py         large files in the background
  importers.py    the kinds of import, in the staging layer of apps/imports
"""
