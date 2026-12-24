"""A small PDF writer for tests: lines of text and ruled tables, enough to stand in for a downloaded AIS."""


import textwrap


def make_pdf(blocks: list) -> bytes:
    """blocks: a string (one line of text) or a list of rows (a ruled table with equal columns)."""
    esc = lambda s: str(s).replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
    pages, ops, y = [], [], 800
    for b in blocks:
        height = 14 if isinstance(b, str) else 16 * len(b) + 8
        if y - height < 40:
            pages.append(ops)
            ops, y = [], 800
        if isinstance(b, str):
            ops.append(f"BT /F1 9 Tf 30 {y} Td ({esc(b)}) Tj ET")
            y -= 14
            continue
        n = max(len(r) for r in b)
        width, top = 535 / n, y + 11
        for i in range(len(b) + 1):
            ops.append(f"30 {top - 16 * i} m 565 {top - 16 * i} l S")
        for j in range(n + 1):
            ops.append(f"{30 + width * j:.1f} {top} m {30 + width * j:.1f} {top - 16 * len(b)} l S")
        for r in b:
            for j, cell in enumerate(r):
                for k, part in enumerate(textwrap.wrap(str(cell), int(width / 3.2)) or [""]):  # long cells wrap, as in the real statement
                    ops.append(f"BT /F1 5 Tf {32 + width * j:.1f} {y + 4 - 6 * k} Td ({esc(part)}) Tj ET")
            y -= 16
        y -= 8
    pages.append(ops)
    objects = ["<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(len(pages)))}] /Count {len(pages)} >>",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, ops in enumerate(pages):
        stream = "0.5 w\n" + "\n".join(ops)
        objects += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>",
                    f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"]
    out, at = "%PDF-1.4\n", []
    for i, o in enumerate(objects, start=1):
        at.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n" + "".join(f"{a:010d} 00000 n \n" for a in at)
    return (out + f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n").encode("latin-1")


def lock(raw: bytes, password: str) -> bytes:
    import io

    from pypdf import PdfReader, PdfWriter
    w = PdfWriter()
    for p in PdfReader(io.BytesIO(raw)).pages:
        w.add_page(p)
    w.encrypt(password)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()
