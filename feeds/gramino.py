"""Gramino (DexShell) -> dostupnosti pre fullgas.shop a nepremokave.sk bez Mergada (30. 12. 2026).

Prepis Mergado projektu „gramino“ (236650):
  * zdroj: partnerský XML feed Gramina (secret GRAMINO_FEED_URL), elementy data/post,
  * varianty = položky so `sku`; rodičia (bez sku) sa vynechajú,
  * `stock` >= 1 -> „Dostupnosť 3-5 dní“, inak „Momentálne nedostupné“ (config.yaml › gramino),
  * posiela sa IBA kód a dostupnosť pri vypredaní – nič iné (názvy, ceny ani viditeľnosť sa nemenia).

Varianty jedného produktu musia byť v jednom SHOPITEM (inak ich import Shoptetu preskočí:
„List all variants of one product in a single item“). Produkt v e-shope = rodič u Gramina + farba
(fullgas páruje automatický import aj po jednom kóde, ako to posielalo Mergado; nepremokave sa zoskupí
podľa produktov e-shopu z cache/gramino-kody.json).

Do feedu ide len kód, ktorý e-shop už má (cache/gramino-kody.json) – inak by Shoptet do existujúceho
produktu doplnil variant bez názvu a ceny. Zoznam pre fullgas sa obnoví z nočného exportu Shoptetu
(Raspberry Pi, súbor shoptet-export-full.xml), pre nepremokave ručne z exportu jeho adminu.

Výstupy:
  public/gramino-fullgas.xml       -> fullgas.shop › Automatické importy › „gramino novy“
  public/gramino-nepremokave.xml   -> nepremokave.sk › Import (ručne; kópia aj v cache/ kvôli dennej úlohe)
  public/gramino-report.json       -> počty a nové kódy Gramina, ktoré e-shop ešte nemá

Spustenie:  GRAMINO_FEED_URL=... python -m feeds.gramino
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from xml.sax.saxutils import escape

import requests
import yaml
from lxml import etree

from feeds.translate import CACHE_DIR, OUT_DIR, ROOT

KODY = CACHE_DIR / "gramino-kody.json"
EXPORT = Path(os.environ.get("SHOPTET_EXPORT_FULL", "shoptet-export-full.xml"))


def fetch_source(url: str) -> list[dict]:
    r = requests.get(url, timeout=300, headers={"User-Agent": "ktz-feeds"})
    r.raise_for_status()
    root = etree.fromstring(r.content, parser=etree.XMLParser(recover=True, huge_tree=True))
    out = []
    for post in root.iter("post"):
        d = {ch.tag: (ch.text or "").strip() for ch in post if isinstance(ch.tag, str)}
        out.append(d)
    return out


def stock(v: str) -> float:
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        return 0.0


def export_codes(path: Path) -> set[str]:
    """Všetky kódy (produkty aj varianty) z exportu Shoptetu."""
    codes: set[str] = set()
    for _, el in etree.iterparse(str(path), tag="SHOPITEM", huge_tree=True, recover=True):
        vs = el.findall("VARIANTS/VARIANT/CODE")
        for c in (vs or el.findall("CODE")):
            if c.text and c.text.strip():
                codes.add(c.text.strip())
        el.clear()
    return codes


def availability(posts: list[dict], cfg: dict) -> dict[str, str]:
    """kód varianty -> dostupnosť pri vypredaní (poradie ako vo feede Gramina)."""
    out: dict[str, str] = {}
    for p in posts:
        code = p.get("sku", "")
        if code:
            out[code] = cfg["dostupnost_skladom"] if stock(p.get("stock", "")) >= 1 else cfg["dostupnost_vypredane"]
    return out


def _item(c: str, a: str) -> str:
    return f"<CODE>{escape(c)}</CODE><AVAILABILITY_OUT_OF_STOCK>{escape(a)}</AVAILABILITY_OUT_OF_STOCK>"


def write_xml(items: list[str], path: Path) -> None:
    path.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<SHOP>\n' + "\n".join(items) + "\n</SHOP>\n", "utf-8")


def fullgas_items(av: dict[str, str], codes: set[str]) -> list[str]:
    """Ako Mergado: jeden SHOPITEM na kód (Automatický import fullgas to páruje podľa kódu)."""
    return [f"<SHOPITEM>{_item(c, a)}</SHOPITEM>" for c, a in av.items() if c in codes]


def nepremokave_items(av: dict[str, str], groups: list) -> list[str]:
    """Podľa štruktúry e-shopu: varianty jedného produktu v jednom SHOPITEM (ručný import to vyžaduje)."""
    out = []
    for kind, codes in groups:
        hit = [c for c in codes if c in av]
        if not hit:
            continue
        if kind == "S":
            out.append(f"<SHOPITEM>{_item(hit[0], av[hit[0]])}</SHOPITEM>")
        else:
            out.append("<SHOPITEM><VARIANTS>" + "".join(f"<VARIANT>{_item(c, av[c])}</VARIANT>" for c in hit)
                       + "</VARIANTS></SHOPITEM>")
    return out


def stats(av: dict[str, str], used: set[str], cfg: dict) -> dict:
    ins = cfg["dostupnost_skladom"]
    return {"varianty": len(used), "dostupne": sum(1 for c in used if av[c] == ins),
            "nedostupne": sum(1 for c in used if av[c] != ins),
            "chyba_v_eshope_skladom": sorted(c for c in av if c not in used and av[c] == ins),
            "chyba_v_eshope_nedostupne": sum(1 for c in av if c not in used and av[c] != ins)}


def main() -> int:
    url = os.environ.get("GRAMINO_FEED_URL", "")
    if not url:
        print("Secret GRAMINO_FEED_URL chýba – Gramino preskočené")
        return 0
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text("utf-8"))["gramino"]
    av = availability(fetch_source(url), cfg)
    if len(av) < cfg.get("min_items", 1):
        raise SystemExit(f"Gramino: len {len(av)} variantov (min {cfg['min_items']}) – feed sa nezverejní")

    kody = json.loads(KODY.read_text("utf-8"))
    if EXPORT.exists() and EXPORT.stat().st_size > 100000:   # nočný export fullgas z Raspberry Pi
        fresh = sorted(set(av) & export_codes(EXPORT))
        if fresh and fresh != kody.get("fullgas"):
            kody["fullgas"] = fresh
            KODY.write_text(json.dumps(kody, ensure_ascii=False, indent=0), "utf-8")

    OUT_DIR.mkdir(exist_ok=True)
    fg = set(kody["fullgas"])
    write_xml(fullgas_items(av, fg), OUT_DIR / "gramino-fullgas.xml")
    groups = kody["nepremokave"]
    write_xml(nepremokave_items(av, groups), OUT_DIR / "gramino-nepremokave.xml")
    npc = {c for _, cs in groups for c in cs}
    report = {"zdroj_variantov": len(av), "fullgas": stats(av, fg & set(av), cfg),
              "nepremokave": stats(av, npc & set(av), cfg)}
    # kópia pre dennú úlohu (nepremokave sa importuje ručne) – commit ju uloží len pri zmene
    (CACHE_DIR / "gramino-nepremokave.xml").write_bytes((OUT_DIR / "gramino-nepremokave.xml").read_bytes())
    (OUT_DIR / "gramino-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
