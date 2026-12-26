"""Denný Shoptet export (všetky produkty, 1× denne) -> podmnožina ACERBIS pre feeds/acerbis.py.

Workflow sťahuje export bez filtra do shoptet-export-full.xml (Filip 26. 12. 2026: export bez filtra, filtruje sa tu).
Acerbis dostane shoptet-export.xml len s produktmi výrobcu ACERBIS – rovnaký obsah ako predtým s &manufacturerId=27.
YCF (feeds/ycf.py) číta celý súbor.

Spustenie:  python -m feeds.shoptet_split [vstup] [výstup] [výrobca]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ITEM = re.compile(rb"<SHOPITEM\b.*?</SHOPITEM>", re.S)


def split(src: Path, dst: Path, manufacturer: str = "ACERBIS") -> int:
    data = src.read_bytes()
    man = re.compile(rb"<MANUFACTURER>(?:<!\[CDATA\[)?\s*" + re.escape(manufacturer.encode()) + rb"\s*(?:\]\]>)?</MANUFACTURER>")
    first = data.find(b"<SHOPITEM")
    head = data[:first] if first >= 0 else b'<?xml version="1.0" encoding="UTF-8"?>\n<SHOP>\n'
    parts, n = [head], 0
    for m in ITEM.finditer(data):
        if man.search(m.group(0)):
            parts.append(m.group(0) + b"\n")
            n += 1
    parts.append(b"</SHOP>\n")
    dst.write_bytes(b"".join(parts))
    return n


if __name__ == "__main__":
    a = sys.argv[1:]
    src = Path(a[0] if a else "shoptet-export-full.xml")
    dst = Path(a[1] if len(a) > 1 else "shoptet-export.xml")
    if not src.exists() or src.stat().st_size < 1000:
        print(f"{src} chýba – podmnožina sa nevytvorí (ostane posledná)")
        sys.exit(0)
    n = split(src, dst, a[2] if len(a) > 2 else "ACERBIS")
    print(f"{dst}: {n} produktov ACERBIS z {src}")
