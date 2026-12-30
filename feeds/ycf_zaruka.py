"""YCF motorky -> predĺžená záruka 3 roky (Shoptet automatický import „YCF záruka (GitHub)“).

Z rovnakých dát ako public/ycf.xml (feeds/ycf.py, Shoptet import #73), vrátane skrytých a vypredaných, vyberie celé motorky YCF / Sunday
a zapíše public/ycf-zaruka.xml len s poľami CODE, APPENDIX a WARRANTY. Shoptet import páruje podľa kódu,
nové produkty nevytvára a aktualizuje iba dodatok k názvu a záruku – zvyšok produktu nemení.

Pravidlo (Filip 25. 12. 2026): 3 roky záruka len na celé motorky YCF (aj Sunday a elektro pitbike YCF);
e-odrážadlá YCF MINI, Stomp a náhradné diely majú 2 roky.

Spúšťa sa po feeds.ycf (použije ním stiahnutý feed dodávateľa):  python -m feeds.ycf_zaruka
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from feeds import ycf

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "public"

# Shoptet: Automatický import „YCF záruka (GitHub)“ – páruje podľa CODE, nové produkty nevytvára, aktualizuje len
# dodatok k názvu (APPENDIX) a záruku (WARRANTY). V importe #73 (YCF) je záruka vypnutá z aktualizácie, inak by ju
# každú hodinu prepísal na „2 roky“ z feedu dodávateľa.
CFG = {
    # celé motorky majú názov „PITBIKE YCF …“ / „PITBIKE SUNDAY …“ (veľkými) alebo „Elektro pitbike YCF …“;
    # diely majú „pitbike“ malými kdekoľvek v názve – preto bez re.I
    "name_match": r"^(PITBIKE (YCF|SUNDAY)\b|Elektro pitbike YCF\b)",
    "name_exclude": r"odrážadl|\bMINI\b|bez motora|karburát|podložk|príslušenstv",
    "appendix": "#GIFTS#predĺžená záruka na 3 roky",   # presne ako doteraz v Shoptete
    "warranty": "3 roky",
    "min_items": 20,                 # menej = chyba, feed sa nezverejní (Shoptet nechá posledný)
}


def is_motorcycle(name: str, cfg: dict) -> bool:
    return bool(re.search(cfg["name_match"], name)) and not re.search(cfg["name_exclude"], name, re.I)


def main() -> int:
    cfg = CFG
    source = ycf.parse_supplier(ycf.load_supplier())
    tr, sl = ycf.load_json(ycf.CACHE_DIR / "ycf.json"), ycf.load_json(ycf.CACHE_DIR / "ycf-slovnik.json")
    products = [ycf.normalize(o) for o in ycf.build(source, tr, sl)]
    items = [(p["CODE"], p["NAME"]) for p in products if p["CODE"] and is_motorcycle(p["NAME"], cfg)]
    items.sort()

    if len(items) < cfg.get("min_items", 1):
        raise RuntimeError(f"len {len(items)} motoriek (min {cfg['min_items']}) – feed sa nezverejní")

    OUT_DIR.mkdir(exist_ok=True)
    rows = "".join(
        f"<SHOPITEM><CODE>{escape(code)}</CODE><APPENDIX>{escape(cfg['appendix'])}</APPENDIX>"
        f"<WARRANTY>{escape(cfg['warranty'])}</WARRANTY></SHOPITEM>\n"
        for code, _ in items)
    (OUT_DIR / "ycf-zaruka.xml").write_text(f'<?xml version="1.0" encoding="utf-8"?>\n<SHOP>\n{rows}</SHOP>\n', "utf-8")
    report = {"feed": "ycf-zaruka", "polozky_dodavatela": len(products), "motorky": len(items),
              "polozky": [f"{c} | {n}" for c, n in items]}
    (OUT_DIR / "ycf-zaruka-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "polozky"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
