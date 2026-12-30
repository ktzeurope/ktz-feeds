"""Úpravy cien v hotových feedoch (public/<feed>.xml) podľa config.yaml › ceny.

Pravidlo: feed, regex názvu (nazov), voliteľne okrem (regex), min = minimálna cena v € s DPH.
Mení len PRICE_VAT; ostatné ostáva. Zoznam zmien: public/ceny-zmeny.json.
Spustenie: python -m feeds.ceny
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml
from lxml import etree

ROOT = Path(__file__).resolve().parent.parent
PUB = ROOT / "public"


def main() -> int:
    rules = yaml.safe_load((ROOT / "config.yaml").read_text("utf-8")).get("ceny") or []
    report = []
    for feed in sorted({r["feed"] for r in rules}):
        path = PUB / f"{feed}.xml"
        if not path.exists():
            report.append({"feed": feed, "chyba": "feed neexistuje"})
            continue
        tree = etree.parse(str(path), etree.XMLParser(strip_cdata=False, huge_tree=True))
        changed = 0
        for it in tree.getroot().iter("SHOPITEM"):
            name, price_el = it.findtext("NAME") or "", it.find("PRICE_VAT")
            if price_el is None or not (price_el.text or "").strip():
                continue
            old = float(price_el.text.replace(",", "."))
            new = old
            for r in (r for r in rules if r["feed"] == feed):
                if re.search(r["nazov"], name, re.I) and not (r.get("okrem") and re.search(r["okrem"], name, re.I)):
                    if "min" in r:
                        new = max(new, float(r["min"]))
            if new != old:
                price_el.text = f"{new:.1f}"
                changed += 1
                report.append({"feed": feed, "kod": it.findtext("CODE"), "nazov": name, "povodna": old, "nova": new})
        if changed:
            tree.write(str(path), encoding="utf-8", xml_declaration=True)
    PUB.mkdir(exist_ok=True)
    (PUB / "ceny-zmeny.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({"zmenene": len([x for x in report if "kod" in x])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
