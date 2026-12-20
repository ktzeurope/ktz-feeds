"""Acerbis – jednorazové zlúčenie farieb na varianty (migrácia pre automatický import Shoptetu).

Feed acerbis.py preskočí produkt, ktorého farba je v Shoptete ešte samostatný produkt (skipped_not_migrated).
Tento skript z exportu Shoptetu pripraví 2 súbory pre ručne spúšťané Automatické importy:

  1-premenovanie.xml  ostatné farby (nie hlavný produkt): CODE -> CODE-OLD, VISIBILITY hidden (sklad sa nemení)
  2-varianty.xml      hlavný produkt (skladom -> viditeľný -> čierny) dostane všetky farby ako varianty
                      s cenou, štandardnou cenou, skladom, dostupnosťou, EAN a cenníkmi (VOC) z pôvodných produktov

Poradie: najprv 1, potom 2. Súbor 2 sa dá vygenerovať aj po importe 1 (údaje berie aj z produktov -OLD),
import 1 je pri opakovaní rovnaký. Produkty -OLD sa po kontrole zmažú a ich URL presmerujú 301 (plan.json).

Spustenie:  SHOPTET_EXPORT_URL=... python -m feeds.acerbis_migrate   (GitHub: Run workflow › akcia migracia-variantov)
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

import requests
import yaml

from feeds.acerbis import OUT_DIR, ROOT, color_sk, fetch_sources, safe_err

OLD = "-OLD"
KEEP = ["EAN", "PRICE_VAT", "STANDARD_PRICE", "STOCK", "AVAILABILITY_OUT_OF_STOCK", "PRICELISTS"]


def T(e: ET.Element, tag: str) -> str:
    return (e.findtext(tag) or "").strip()


def raw(e: ET.Element) -> str:
    return ET.tostring(e, encoding="unicode")


def stock(it: ET.Element) -> float:
    try:
        return float((it.findtext("STOCK/AMOUNT") or "0").replace(",", "."))
    except ValueError:
        return 0.0


def plan_groups(items: list[ET.Element], bases: dict[str, str]) -> tuple[list[dict], list[str]]:
    """bases: základný kód Acerbis -> kategória feedu. Vráti skupiny na zlúčenie a preskočené základy
    (už majú produkt s variantmi -> riešiť ručne)."""
    by_base: dict[str, list[ET.Element]] = {}
    with_vars: set[str] = set()
    for it in items:
        vs = it.findall("VARIANTS/VARIANT")
        codes = [T(v, "CODE") for v in vs] if vs else [T(it, "CODE")]
        for c in codes:
            m = re.match(r"^(\d{7})\.", c)
            if not m or m.group(1) not in bases:
                continue
            if vs:
                with_vars.add(m.group(1))
            else:
                by_base.setdefault(m.group(1), []).append(it)
    groups, manual = [], []
    for base, its in sorted(by_base.items()):
        if base in with_vars:
            manual.append(base)
            continue
        seen, uniq = set(), []
        for it in its:
            code = T(it, "CODE").removesuffix(OLD)
            if code not in seen:
                seen.add(code)
                uniq.append(it)
        live = [it for it in uniq if not T(it, "CODE").endswith(OLD)]
        if not live:
            manual.append(base)
            continue

        def score(it):
            return (0 if stock(it) > 0 else 1, 0 if T(it, "VISIBILITY") == "visible" else 1,
                    0 if T(it, "CODE")[8:].startswith("090") else 1, T(it, "CODE"))
        main = sorted(live, key=score)[0]
        others = [it for it in uniq if it is not main]
        groups.append({"base": base, "category": bases[base], "main": main, "others": others,
                       "all": [main] + sorted(others, key=lambda i: T(i, "CODE"))})
    return groups, manual


def build(groups: list[dict], colors: dict[str, str]) -> tuple[str, str, list[dict]]:
    a, b, plan = [], [], []
    for g in groups:
        for o in g["others"]:
            code = T(o, "CODE").removesuffix(OLD)
            a.append(f"<SHOPITEM><GUID>{T(o, 'GUID')}</GUID><CODE>{escape(code + OLD)}</CODE>"
                     "<VISIBILITY>hidden</VISIBILITY></SHOPITEM>")
        vis = any(T(i, "VISIBILITY") == "visible" for i in g["all"]) and T(g["main"], "VISIBILITY") != "visible"
        vars_ = []
        for it in g["all"]:
            code = T(it, "CODE").removesuffix(OLD)
            keep = "".join(raw(it.find(t)) for t in KEEP if it.find(t) is not None)
            vars_.append(f"<VARIANT><CODE>{escape(code)}</CODE><PARAMETERS><PARAMETER><NAME>Farba</NAME>"
                         f"<VALUE>{escape(colors.get(code[8:], code[8:]))}</VALUE></PARAMETER></PARAMETERS>{keep}</VARIANT>")
        b.append(f"<SHOPITEM><GUID>{T(g['main'], 'GUID')}</GUID>"
                 + ("<VISIBILITY>visible</VISIBILITY>" if vis else "")
                 + "<VARIANTS>" + "".join(vars_) + "</VARIANTS></SHOPITEM>")
        plan.append({"base": g["base"], "category": g["category"],
                     "main": {"id": g["main"].get("id"), "code": T(g["main"], "CODE")},
                     "old": [{"id": o.get("id"), "code": T(o, "CODE").removesuffix(OLD)} for o in g["others"]]})
    wrap = lambda xs: '<?xml version="1.0" encoding="UTF-8"?>\n<SHOP>\n' + "\n".join(xs) + "\n</SHOP>\n"
    return wrap(a), wrap(b), plan


def main() -> int:
    acfg = yaml.safe_load((ROOT / "config.yaml").read_text("utf-8"))["acerbis"]
    url = os.environ.get("SHOPTET_EXPORT_URL", "")
    if not url:
        print("chýba SHOPTET_EXPORT_URL")
        return 1
    only = [x for x in os.environ.get("MIGRACIA_KATEGORIE", "").replace(",", " ").split() if x]
    bases: dict[str, str] = {}
    colors: dict[str, str] = {}
    for name, cat in acfg["categories"].items():
        if only and name not in only:
            continue
        try:
            prods = fetch_sources(cat, os.environ.get("ACERBIS_TOKEN", ""))
        except Exception as e:
            print(f"{name}: Marketing Tool – {safe_err(e)}")
            return 1
        for code, p in prods.items():
            bases.setdefault(code, name)
            for c in p.get("Colors", []):
                colors.setdefault(c["ColorCode"], color_sk(c))
    sep = "&" if "?" in url else "?"
    try:
        r = requests.get(f"{url}{sep}manufacturerId={acfg['shoptet_manufacturer_id']}", timeout=300)
        r.raise_for_status()
        items = list(ET.fromstring(r.content).iter("SHOPITEM"))
    except Exception as e:
        print(f"Shoptet export: {safe_err(e)}")
        return 1
    groups, manual = plan_groups(items, bases)
    a, b, plan = build(groups, colors)
    token = os.environ.get("MIGRACIA_TOKEN") or secrets.token_hex(8)
    out = OUT_DIR / f"migracia-{token}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "1-premenovanie.xml").write_text(a, "utf-8")
    (out / "2-varianty.xml").write_text(b, "utf-8")
    (out / "plan.json").write_text(json.dumps({"groups": plan, "manual": manual}, ensure_ascii=False, indent=1), "utf-8")
    per_cat: dict[str, list[int]] = {}
    for p in plan:
        x = per_cat.setdefault(p["category"], [0, 0])
        x[0] += 1
        x[1] += len(p["old"])
    lines = [f"# Acerbis – migrácia farieb na varianty", "",
             f"- 1. import (premenovanie): https://ktzeurope.github.io/ktz-feeds/migracia-{token}/1-premenovanie.xml",
             f"- 2. import (varianty): https://ktzeurope.github.io/ktz-feeds/migracia-{token}/2-varianty.xml",
             f"- plán: https://ktzeurope.github.io/ktz-feeds/migracia-{token}/plan.json", "",
             "| kategória | produkty (hlavné) | farby -> -OLD |", "|---|---:|---:|"]
    lines += [f"| {k} | {v[0]} | {v[1]} |" for k, v in sorted(per_cat.items())]
    lines += ["", f"Ručne (už majú varianty): {', '.join(manual) or '-'}"]
    md = "\n".join(lines) + "\n"
    print(md)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
