"""Tomanon (STOMP) -> Shoptet kompletný feed bez Mergada.

Prepis pravidiel Mergado projektu „Tomanon new“ (349453) z 28. 12. 2026:
  * vstup: Heureka CZ feed tomanon.cz (CZK, česky),
  * kód T_<PRODUCTNO> (bez PRODUCTNO T_<ITEM_ID>), dodávateľ tomanon,
  * preklad názvu a popisu CS -> SK (cache/tomanon.json, rovnaká ako feeds.translate),
  * krátky popis = popis bez HTML skrátený na 100 znakov, bez slova Tomanon,
  * popis naformátovaný na HTML (odseky, odrážky) a bez slova Tomanon,
  * cena CZK / kurz, zaokrúhlenie nahor na 0,1 €; nad 500 € na desiatky,
  * výrobca podľa názvu, dostupnosť mimo skladu,
  * vynechané nechcené produkty (config.yaml › tomanon.skryt),
  * celé motorky majú atypickú dopravu = nadrozmerný balík (config.yaml › tomanon.atypicke, 30. 12. 2026).

Výstup: public/tomanon.xml (Shoptet kompletný) + public/tomanon-report.json.
S MERGADO_TOKEN porovná výsledok s výstupom Mergada (public/tomanon-porovnanie.json) –
kým sa nezhoduje, Shoptet berie feed ďalej z Mergada.

Spustenie:  python -m feeds.tomanon            (GOOGLE_TRANSLATE_KEY / MERGADO_TOKEN voliteľné)
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from pathlib import Path
from xml.sax.saxutils import escape

import requests
import yaml
from lxml import etree

from feeds.translate import CACHE_DIR, OUT_DIR, ROOT, Budget, GoogleTranslate, fetch_products, h

NAME = "tomanon"

# --- pravidlá popisu (Mergado „formatovanie popisu na HTML“ a „kratky popis bez tomanon“) ------------------
_TOMANON = [
    (r",\s*(?<![/.\w])[Tt]omanon(?![.\w])", ""),
    (r"(?<![/.\w])[Tt]omanon(?![.\w]),\s*", ""),
    (r"\s*(?<![/.\w])[Tt]omanon(?![.\w])", ""),
]
_ORIGINAL = [
    (r"(?i)^(<p>)?originál\w*\s+pitbike\s*;\s*", r"\1Originálny diel pre pitbike: "),
    (r"(?i)^(<p>)?originál\w*\s+pitbike,?\s+([^;<]{1,60}?)\s*;\s*", r"\1Originálny diel pre pitbike \2: "),
    (r"(?i)^(<p>)?pitbike\s*;\s*", r"\1Diel pre pitbike: "),
    (r"(?i)^(<p>)?pitbike,?\s+([^;<]{1,60}?)\s*;\s*", r"\1Diel pre pitbike \2: "),
    (r"(?i)^(<p>)?originál\w*\s+([^;<,]{1,40}?),\s*diel\s+(na\s+[^;<]{1,40}?)\s*;\s*", r"\1Originálny diel \2 \3: "),
    (r"(?i)^(<p>)?originál\w*\s+([^;<]{1,60}?)\s*;\s*", r"\1Originálny diel \2: "),
    (r"(?i)^(<p>)?originál\w*\s*;\s*", r"\1Originálny diel: "),
    (r"Originálny diel diel", "Originálny diel"),
]
DESC_RULES = [
    (r"&nbsp;", ""),
    (r"\r", ""),
    (r"(?m)^[^\S\n]*\t\s*(\S.*?)[^\S\n]*$", r"<li>\1</li>"),
    (r"</li>\s*<li>", "</li><li>"),
    (r"(?m)^(<li>.*</li>)$", r"<ul>\1</ul>"),
    (r"(?m)^[^\S\n]*([^\s<].*?)[^\S\n]*$", r"<p>\1</p>"),
    (r"(?i)<p>(náhradn[íý] di[eí]l pr[oe] modely?:?)</p>", r"<p><strong>\1</strong></p>"),
    (r"\n+", ""),
    *_TOMANON,
    *_ORIGINAL,
]
SHORT_RULES = [*_TOMANON, *_ORIGINAL]

# preklady prevzaté z Mergada už úvod „Originálny diel …:“ majú – druhé použitie by zmenilo ďalšiu „;“
_DONE = re.compile(r"^(<p>)?(Originálny diel|Diel pre pitbike)[^;<]*?: ")


def _apply(text: str, rules) -> str:
    skip_original = bool(_DONE.match(text))
    for pat, rep in rules:                       # Mergado: regex, bez ohľadu na veľkosť písmen
        if skip_original and (pat, rep) in _ORIGINAL:
            continue
        text = re.sub(pat, rep, text, flags=re.IGNORECASE)
    return text


def _strip_tags(text: str) -> str:
    """Text bez HTML s jednou medzerou medzi slovami (značky aj zalomenia = medzera)."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()


def _truncate(text: str, limit: int = 100, append: str = "…") -> str:
    """Skrátenie po celých slovách ako Mergado (truncating, max. 100 znakov + „…“)."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if not text[limit].isspace():                      # rozdelené slovo celé preč
        spaces = [m.start() for m in re.finditer(r"\s", cut)]
        if spaces:
            cut = cut[: spaces[-1]]
    return cut.rstrip() + append


def price_eur(czk: str, rate: float) -> str:
    """CZK -> EUR: nahor na 0,1 €; nad 500 € matematicky na desiatky (Mergado pravidlá 8, 10, 12)."""
    p = (Decimal(str(czk).replace(",", ".")) / Decimal(str(rate))).quantize(Decimal("0.1"), ROUND_CEILING)
    if p > 500:
        return str(int((p / 10).quantize(Decimal("1"), ROUND_HALF_UP) * 10))
    return f"{p:.1f}"


def fetch_source(url: str) -> list[dict]:
    r = requests.get(url, timeout=300, headers={"User-Agent": "ktz-feeds"})
    r.raise_for_status()
    root = etree.fromstring(r.content, parser=etree.XMLParser(recover=True, huge_tree=True))
    items = []
    for it in root.iter("SHOPITEM"):
        d: dict = {"IMGURL_ALTERNATIVE": []}
        for ch in it:
            if not isinstance(ch.tag, str):
                continue
            if ch.tag == "IMGURL_ALTERNATIVE":
                d["IMGURL_ALTERNATIVE"].append((ch.text or "").strip())
            elif len(ch) == 0:
                d[ch.tag] = (ch.text or "").strip()
        items.append(d)
    return items


def hidden(item: dict, cfg: dict) -> bool:
    name = item.get("PRODUCTNAME", "").casefold()
    if any(w.casefold() in name for w in cfg.get("nazov_obsahuje", [])):
        return True
    return item.get("PRODUCTNO", "") in set(map(str, cfg.get("kody", [])))


def atypical(name: str, price: str, cfg: dict) -> bool:
    """Celá motorka (doručuje sa na palete): cena od min_cena a v názve nie je samotný motor ani iný diel."""
    return float(price) >= cfg["min_cena"] and not re.search(cfg["okrem"], name, re.I)


def build(items: list[dict], cfg: dict, cache: dict, translate) -> tuple[list[dict], dict]:
    out, skipped, untranslated = [], 0, 0
    for it in items:
        if hidden(it, cfg["skryt"]):
            skipped += 1
            continue
        code = "T_" + (it.get("PRODUCTNO") or it.get("ITEM_ID", ""))
        name_cs, desc_cs = it.get("PRODUCTNAME", ""), it.get("DESCRIPTION", "")
        name = html.unescape(translate(name_cs) or name_cs)
        desc_sk = translate(desc_cs)
        if (name_cs and not translate(name_cs)) or (desc_cs and desc_sk is None):
            untranslated += 1
        desc_sk = desc_sk if desc_sk is not None else desc_cs
        short = _apply(_truncate(_strip_tags(desc_sk)), SHORT_RULES).strip()
        desc = _apply(desc_sk, DESC_RULES)
        manufacturer = it.get("MANUFACTURER", "")
        for word, brand in cfg.get("vyrobca_podla_nazvu", {}).items():
            if word.casefold() in name.casefold():
                manufacturer = brand
        images = [u for u in [it.get("IMGURL", ""), *it["IMGURL_ALTERNATIVE"]] if u]
        price = price_eur(it.get("PRICE_VAT", "0") or "0", cfg["kurz_czk_eur"])
        out.append({
            "CODE": code, "NAME": name, "SHORT_DESCRIPTION": short, "DESCRIPTION": desc,
            "MANUFACTURER": manufacturer, "SUPPLIER": "tomanon",
            "CATEGORY": it.get("CATEGORYTEXT", ""), "IMAGES": images,
            "PRICE_VAT": price, "ATYPICAL": "1" if atypical(name, price, cfg["atypicke"]) else "0",
            "CURRENCY": "EUR", "AVAILABILITY_OUT_OF_STOCK": cfg["dostupnost_mimo_skladu"],
            "AVAILABILITY_IN_STOCK": cfg.get("dostupnost_skladom", "Skladem"),
            "ORIG_URL": it.get("URL", ""), "ITEM_ID": it.get("ITEM_ID", ""),
        })
    bikes = [f"{p['CODE']} | {p['NAME']}" for p in out if p["ATYPICAL"] == "1"]
    return out, {"source_items": len(items), "skipped": skipped, "items": len(out), "untranslated": untranslated,
                 "atypicke": bikes}


def write_xml(products: list[dict], path: Path) -> None:
    e = lambda s: escape(str(s))
    with open(path, "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n<SHOP>\n')
        for p in products:
            f.write("<SHOPITEM>")
            f.write(f"<CODE>{e(p['CODE'])}</CODE><ITEM_TYPE>product</ITEM_TYPE>")
            f.write(f"<NAME>{e(p['NAME'])}</NAME>")
            f.write(f"<SHORT_DESCRIPTION>{e(p['SHORT_DESCRIPTION'])}</SHORT_DESCRIPTION>")
            f.write(f"<DESCRIPTION><![CDATA[{p['DESCRIPTION'].replace(']]>', ']]&gt;')}]]></DESCRIPTION>")
            f.write(f"<MANUFACTURER>{e(p['MANUFACTURER'])}</MANUFACTURER><SUPPLIER>{e(p['SUPPLIER'])}</SUPPLIER>")
            f.write(f"<CATEGORIES><CATEGORY>{e(p['CATEGORY'])}</CATEGORY></CATEGORIES>")
            f.write("<IMAGES>" + "".join(f"<IMAGE>{e(u)}</IMAGE>" for u in p["IMAGES"]) + "</IMAGES>")
            f.write(f"<ATYPICAL_PRODUCT><ATYPICAL_SHIPPING>{p['ATYPICAL']}</ATYPICAL_SHIPPING></ATYPICAL_PRODUCT>")
            f.write(f"<PRICE_VAT>{p['PRICE_VAT']}</PRICE_VAT><CURRENCY>{p['CURRENCY']}</CURRENCY>")
            f.write(f"<AVAILABILITY_OUT_OF_STOCK>{e(p['AVAILABILITY_OUT_OF_STOCK'])}</AVAILABILITY_OUT_OF_STOCK>")
            f.write(f"<AVAILABILITY_IN_STOCK>{e(p['AVAILABILITY_IN_STOCK'])}</AVAILABILITY_IN_STOCK>")
            f.write(f"<ORIG_URL>{e(p['ORIG_URL'])}</ORIG_URL><VISIBILITY>visible</VISIBILITY>")
            f.write("</SHOPITEM>\n")
        f.write("</SHOP>\n")


def compare(products: list[dict], mergado: list[dict]) -> dict:
    """Porovnanie s výstupom Mergada. Mergado API nedáva príznak skrytia, preto „len_v_mergade“
    obsahuje aj produkty skryté v Mergade (pravidlo „skryt nechcene“) – u nás chýbajú správne."""
    def val(d, k):
        v = d.get(k)
        if isinstance(v, list):
            return v[0] if v else ""
        return v or ""
    ours = {p["CODE"]: p for p in products}
    theirs = {}
    for m in mergado:
        code = val(m["output"], "CODE")
        if code:
            theirs[code] = m["output"]
    fields = ["NAME", "PRICE_VAT", "SHORT_DESCRIPTION", "DESCRIPTION", "MANUFACTURER"]
    diffs = {f: [] for f in fields}
    for code in sorted(set(ours) & set(theirs)):
        for f in fields:
            a, b = str(ours[code][f]).strip(), str(val(theirs[code], f)).strip()
            if f == "PRICE_VAT":
                try:
                    same = abs(float(a) - float(b.replace(",", "."))) < 0.051
                except ValueError:
                    same = a == b
            elif f == "SHORT_DESCRIPTION":
                # Mergado skracoval surový preklad so zalomeniami riadkov, my text z HTML popisu –
                # miesto orezu sa môže líšiť o slovo; zhoda = rovnaký začiatok (prvých 70 znakov)
                a2, b2 = (re.sub(r"\s+", " ", x).rstrip("…").strip() for x in (a, b))
                same = a2 == b2 or (len(a2) >= 70 and len(b2) >= 70 and a2[:70] == b2[:70])
            else:
                same = a == b
            if not same:
                diffs[f].append({"CODE": code, "nase": a[:300], "mergado": b[:300]})
    return {
        "spolocne": len(set(ours) & set(theirs)),
        "len_u_nas": sorted(set(ours) - set(theirs))[:200], "len_u_nas_pocet": len(set(ours) - set(theirs)),
        "len_v_mergade": sorted(set(theirs) - set(ours))[:200], "len_v_mergade_pocet": len(set(theirs) - set(ours)),
        "rozdiely_pocet": {f: len(v) for f, v in diffs.items()},
        "rozdiely": {f: v[:50] for f, v in diffs.items()},
    }


def main() -> int:
    conf = yaml.safe_load((ROOT / "config.yaml").read_text("utf-8"))
    cfg, tcfg = conf["tomanon"], conf["translation"]
    CACHE_DIR.mkdir(exist_ok=True)
    OUT_DIR.mkdir(exist_ok=True)
    cache_file = CACHE_DIR / f"{NAME}.json"
    cache: dict = json.loads(cache_file.read_text("utf-8")) if cache_file.exists() else {}

    items = fetch_source(cfg["zdroj"])
    if len(items) < cfg.get("min_items", 1):
        raise SystemExit(f"Tomanon: len {len(items)} položiek (min {cfg['min_items']}) – feed sa nezverejní")

    # preklad iba textov, ktoré v cache ešte nie sú (s rovnakými limitmi ako feeds.translate)
    key = os.environ.get("GOOGLE_TRANSLATE_KEY", "")
    budget = Budget(tcfg["max_chars_per_run"], tcfg["max_chars_per_month"], CACHE_DIR / "_usage.json")
    texts = {t for it in items if not hidden(it, cfg["skryt"])
             for t in (it.get("PRODUCTNAME", ""), it.get("DESCRIPTION", "")) if t}
    names = {it.get("PRODUCTNAME", "") for it in items}
    missing = sorted(t for t in texts if h(t) not in cache)
    if key and missing:
        gt = GoogleTranslate(key, tcfg["source_lang"], tcfg["target_lang"])
        todo = [t for t in missing if budget.take(len(t))]
        for fmt, group in (("text", [t for t in todo if t in names]), ("html", [t for t in todo if t not in names])):
            if group:
                for src, dst in zip(group, gt.translate(group, fmt)):
                    cache[h(src)] = dst
        if todo:
            cache_file.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), "utf-8")
        budget.save()

    products, report = build(items, cfg, cache, lambda t: cache.get(h(t)) if t else "")
    write_xml(products, OUT_DIR / "tomanon.xml")

    mergado_token = os.environ.get("MERGADO_TOKEN", "")
    if mergado_token:
        try:
            full = compare(products, fetch_products(cfg["mergado_project"], mergado_token))
            (OUT_DIR / "tomanon-porovnanie.json").write_text(json.dumps(full, ensure_ascii=False, indent=1), "utf-8")
            report["porovnanie"] = {k: v for k, v in full.items() if k not in ("rozdiely", "len_u_nas", "len_v_mergade")}
        except Exception as e:  # porovnanie nesmie zhodiť feed
            report["porovnanie_chyba"] = str(e)
    (OUT_DIR / "tomanon-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
