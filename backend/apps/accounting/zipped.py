"""A ZIP with a password, the strong kind (AES-256, WinZip's AE-2). Python's own zipfile can read such a file's list but not write one.
7-Zip, WinRAR and WinZip open it; the built-in ZIP folder of Windows does not know this encryption."""
from __future__ import annotations

import hashlib
import hmac
import os
import struct
import zlib

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


def _stream(key: bytes, n: int) -> bytes:
    """Counter mode with a little-endian counter that starts at 1, as WinZip does it."""
    blocks = b"".join(i.to_bytes(16, "little") for i in range(1, (n + 15) // 16 + 1))
    e = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return e.update(blocks)[:n]


def _xor(a: bytes, b: bytes) -> bytes:
    return (int.from_bytes(a, "little") ^ int.from_bytes(b, "little")).to_bytes(len(a), "little") if a else b""


def make(files: list[tuple[str, bytes]], password: str) -> bytes:
    out, index = bytearray(), bytearray()
    extra = struct.pack("<HHH2sBH", 0x9901, 7, 2, b"AE", 3, 8)
    for name, data in files:
        c = zlib.compressobj(6, zlib.DEFLATED, -15)
        packed = c.compress(data) + c.flush()
        salt = os.urandom(16)
        keys = hashlib.pbkdf2_hmac("sha1", password.encode(), salt, 1000, 66)
        body = b"".join(_xor(packed[i:i + 65536], s) for i, s in ((i, s) for i, s in _parts(keys[:32], len(packed))))
        whole = salt + keys[64:] + body + hmac.new(keys[32:64], body, "sha1").digest()[:10]
        n, at = name.encode("utf-8"), len(out)
        head = struct.pack("<HHHHHIII", 51, 0x0801, 99, 0, 0x21, 0, len(whole), len(data))
        out += b"PK\x03\x04" + head + struct.pack("<HH", len(n), len(extra)) + n + extra + whole
        index += b"PK\x01\x02" + struct.pack("<H", 51) + head + struct.pack("<HHHHHII", len(n), len(extra), 0, 0, 0, 0, at) + n + extra
    return bytes(out + index + b"PK\x05\x06" + struct.pack("<HHHHIIH", 0, 0, len(files), len(files), len(index), len(out), 0))


def _parts(key: bytes, n: int):
    s = _stream(key, n)
    for i in range(0, n, 65536):
        yield i, s[i:i + 65536]


def opened(data: bytes, password: str) -> dict[str, bytes]:
    """Reads what `make` wrote; for the tests and for taking a backup back."""
    import io
    import zipfile
    got = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for i in z.infolist():
            n, e = struct.unpack("<HH", data[i.header_offset + 26:i.header_offset + 30])
            raw = data[i.header_offset + 30 + n + e:][:i.compress_size]
            salt, check, body, mac = raw[:16], raw[16:18], raw[18:-10], raw[-10:]
            keys = hashlib.pbkdf2_hmac("sha1", password.encode(), salt, 1000, 66)
            if keys[64:] != check or not hmac.compare_digest(hmac.new(keys[32:64], body, "sha1").digest()[:10], mac):
                raise ValueError("The password is not right")
            got[i.filename] = zlib.decompress(_xor(body, _stream(keys[:32], len(body))), -15)
    return got
