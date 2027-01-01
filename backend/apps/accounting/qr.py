"""A QR code for the UPI line of an invoice: byte mode, error correction M, up to version 10 (213 signs). ISO/IEC 18004."""
from __future__ import annotations

# version: (check words of each block, blocks of the first size, data words in them, blocks of the second size, data words in them)
SIZE = {1: (10, 1, 16, 0, 0), 2: (16, 1, 28, 0, 0), 3: (26, 1, 44, 0, 0), 4: (18, 2, 32, 0, 0), 5: (24, 2, 43, 0, 0), 6: (16, 4, 27, 0, 0), 7: (18, 4, 31, 0, 0), 8: (22, 2, 38, 2, 39), 9: (22, 3, 36, 2, 37), 10: (26, 4, 43, 1, 44)}
CROSS = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}
EXP, LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    EXP[_i] = EXP[_i + 255] = _x
    LOG[_x] = _i
    _x = (_x << 1) ^ (0x11D if _x & 128 else 0)


def _check(data: list[int], n: int) -> list[int]:
    g = [1]
    for i in range(n):
        g = [(g[j] if j < len(g) else 0) ^ (EXP[LOG[g[j - 1]] + i] if j and g[j - 1] else 0) for j in range(len(g) + 1)]
    r = data + [0] * n
    for i in range(len(data)):
        f = r[i]
        if f:
            for j, c in enumerate(g):
                r[i + j] ^= EXP[LOG[c] + LOG[f]] if c else 0
    return r[len(data):]


def _words(text: str) -> tuple[int, list[int]]:
    raw = text.encode()
    for v, (ec, a, x, c, y) in SIZE.items():
        room = a * x + c * y
        long = 16 if v > 9 else 8
        if 4 + long + 8 * len(raw) <= 8 * room:
            break
    else:
        raise ValueError("too long for the code")
    bits = "0100" + f"{len(raw):0{long}b}" + "".join(f"{z:08b}" for z in raw)
    bits += "0" * min(4, 8 * room - len(bits))
    bits += "0" * (-len(bits) % 8)
    data = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    data += [0xEC if i % 2 == 0 else 0x11 for i in range(room - len(data))]
    blocks, at = [], 0
    for n in [x] * a + [y] * c:
        blocks.append(data[at:at + n])
        at += n
    checks = [_check(z, ec) for z in blocks]
    out = [z[i] for i in range(max(x, y)) for z in blocks if i < len(z)]
    return v, out + [z[i] for i in range(ec) for z in checks]


MASKS = [lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0, lambda r, c: (r + c) % 3 == 0, lambda r, c: (r // 2 + c // 3) % 2 == 0, lambda r, c: r * c % 2 + r * c % 3 == 0,
         lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0, lambda r, c: ((r + c) % 2 + r * c % 3) % 2 == 0]


def _bch(v: int, poly: int, n: int) -> int:
    d = v << n
    while d.bit_length() > n:
        d ^= poly << (d.bit_length() - poly.bit_length())
    return v << n | d


def _bad(m: list[list[int]]) -> int:
    """The worse a mask is to read, the more points."""
    n, p = len(m), 0
    for rows in (m, [list(x) for x in zip(*m)]):
        for r in rows:
            run = 1
            for i in range(1, n + 1):
                if i < n and r[i] == r[i - 1]:
                    run += 1
                else:
                    p += run - 2 if run >= 5 else 0
                    run = 1
            s = "".join(map(str, r))
            p += 40 * (s.count("10111010000") + s.count("00001011101"))
    p += 3 * sum(m[i][j] == m[i + 1][j] == m[i][j + 1] == m[i + 1][j + 1] for i in range(n - 1) for j in range(n - 1))
    return p + 10 * int(abs(sum(map(sum, m)) * 100 / n / n - 50) // 5)


def rows_of(text: str) -> list[str]:
    """The code as lines of 0 and 1."""
    v, words = _words(text)
    n = 17 + 4 * v
    m = [[None] * n for _ in range(n)]
    for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= r0 + r < n and 0 <= c0 + c < n:
                    m[r0 + r][c0 + c] = int(0 <= r <= 6 and 0 <= c <= 6 and (r in (0, 6) or c in (0, 6) or 2 <= r <= 4 and 2 <= c <= 4))
    for i in range(8, n - 8):
        m[6][i] = m[i][6] = 1 - i % 2
    for r in CROSS[v]:
        for c in CROSS[v]:
            if m[r][c] is None or 6 in (r, c) and not ((r, c) in ((6, 6), (6, n - 7), (n - 7, 6))):
                for i in range(-2, 3):
                    for j in range(-2, 3):
                        m[r + i][c + j] = int(max(abs(i), abs(j)) != 1)
    fixed = [(8, i) for i in range(9)] + [(i, 8) for i in range(8)] + [(8, n - 1 - i) for i in range(8)] + [(n - 1 - i, 8) for i in range(8)]
    for r, c in fixed:
        if m[r][c] is None:
            m[r][c] = 0
    m[n - 8][8] = 1
    if v >= 7:
        bits = _bch(v, 0x1F25, 12)
        for i in range(18):
            m[i // 3][n - 11 + i % 3] = m[n - 11 + i % 3][i // 3] = bits >> i & 1
    free = [[x is None for x in r] for r in m]
    bits, at, up = "".join(f"{w:08b}" for w in words), 0, True
    c = n - 1
    while c > 0:
        if c == 6:
            c -= 1
        for r in range(n - 1, -1, -1) if up else range(n):
            for k in (c, c - 1):
                if m[r][k] is None:
                    m[r][k] = int(bits[at]) if at < len(bits) else 0
                    at += 1
        up, c = not up, c - 2
    best = None
    for k, f in enumerate(MASKS):
        t = [[x ^ int(free[r][c] and f(r, c)) for c, x in enumerate(row)] for r, row in enumerate(m)]
        fmt = _bch(k, 0x537, 10) ^ 0x5412  # level M is 00
        for i in range(15):
            b = fmt >> i & 1
            t[(i if i < 6 else i + 1 if i < 8 else n - 15 + i)][8] = b
            t[8][(n - 1 - i if i < 8 else 7 if i == 8 else 14 - i)] = b
        t[n - 8][8] = 1
        bad = _bad(t)
        if best is None or bad < best[0]:
            best = bad, t
    return ["".join(map(str, r)) for r in best[1]]
