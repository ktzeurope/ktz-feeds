"""Produkty zmazané z fullgas.shop (config.yaml › zmazane) vyhodí z hotových feedov pre Shoptet.

Bez toho by ich ďalší automatický import v e-shope vytvoril znova. Zoznam dopĺňa skill „zmaž produkt“.
Kód je presne taký ako v Shoptete (Y_…, T_…, 0024253.313). Acerbis bez farby (0024253) = všetky farby produktu.
Beží po vytvorení všetkých feedov, tesne pred zverejnením. Google feed rieši Shoptet sám (zmazaný produkt v ňom nie je).
Výsledok: public/zmazane-report.json. Spustenie: python -m feeds.zmazane
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml
from lxml import etree

ROOT = Path(__file__).resolve().parent.parent
PUB = ROOT / "public"
FEEDY = ["ycf", "ycf-zaruka", "tomanon", "acerbis", "gramino-fullgas"]     # len feedy, ktoré importuje fullgas.shop


def is_deleted(code: str, codes: set[str]) -> bool:
    if code in codes:
        return True
    m = re.fullmatch(r"(\d{7})\.\w+", code)          # Acerbis: kód produktu.kód farby
    return bool(m and m.group(1) in codes)


def clean(root, codes: set[str]) -> list[str]:
    removed = []
    for it in list(root.iter("SHOPITEM")):
        variants = it.findall("VARIANTS/VARIANT")
        if variants:
            hit = [v for v in variants if is_deleted((v.findtext("CODE") or "").strip(), codes)]
            removed += [v.findtext("CODE").strip() for v in hit]
            if len(hit) == len(variants):
                it.getparent().remove(it)
            else:
                for v in hit:
                    v.getparent().remove(v)
        elif is_deleted((it.findtext("CODE") or "").strip(), codes):
            removed.append(it.findtext("CODE").strip())
            it.getparent().remove(it)
    return removed


def main() -> int:
    conf = yaml.safe_load((ROOT / "config.yaml").read_text("utf-8")).get("zmazane") or []
    bad = [c for c in conf if not isinstance(c, str)]
    if bad:                                           # 0024253 bez úvodzoviek by YAML prečítal ako číslo
        raise SystemExit(f"config.yaml › zmazane: kódy musia byť v úvodzovkách: {bad}")
    codes, report = {c.strip() for c in conf if c.strip()}, {}
    for name in FEEDY if codes else []:
        path = PUB / f"{name}.xml"
        if not path.exists():
            continue
        tree = etree.parse(str(path), etree.XMLParser(strip_cdata=False, huge_tree=True))
        removed = clean(tree.getroot(), codes)
        if removed:
            tree.write(str(path), encoding="utf-8", xml_declaration=True)
            report[name] = sorted(removed)
    PUB.mkdir(exist_ok=True)
    out = {"v_zozname": len(codes), "vyhodene": report}
    (PUB / "zmazane-report.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
