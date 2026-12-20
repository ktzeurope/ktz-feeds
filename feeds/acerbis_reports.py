"""Acerbis – týždenný report a štvrťročná kontrola (len čítanie, nič nemení).

  python -m feeds.acerbis_reports weekly      -> public/acerbis-tyzden.md
  python -m feeds.acerbis_reports quarterly   -> public/acerbis-kontrola.md + public/acerbis-kontrola.json

Týždenný report: novinky a naskladnenia za 7 dní, sledované novinky, kódy z Marketing Tool, ktoré ešte nemajú
cenu na www.acerbis.com (informácia, nič sa s nimi nerobí), chyby posledného behu.

Štvrťročná kontrola: všetky produkty ACERBIS z exportu Shoptetu porovná s verejným katalógom acerbis4you.com
(katalóg = len tovar skladom) a navrhne dostupnosť pri vypredaní. Zmeny sa robia až po schválení – schválené kódy sa
zapíšu do cache/acerbis_state.json -> "availability" a denný feed ich pošle do Shoptetu.
"""
from __future__ import annotations

import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date, timedelta

import requests
import yaml

from feeds.acerbis import CACHE_DIR, OUT_DIR, ROOT, a4y_in_stock, safe_err

CODE_RE = re.compile(r"^\d{7}\.[0-9A-Z]{2,4}$")


def load(path, default):
    return json.loads(path.read_text("utf-8")) if path.exists() else default


def lst(codes, limit=200) -> str:
    codes = list(codes)
    out = ", ".join(f"`{c}`" for c in codes[:limit])
    return out + (f" … a ďalších {len(codes) - limit}" if len(codes) > limit else "")


# ---------------------------------------------------------------- týždenný report
def weekly(state: dict, report: list, today: date, on_req: str = "Momentálne nedostupné") -> str:
    since = (today - timedelta(days=7)).isoformat()
    events = [e for e in state.get("log", []) if e.get("date", "") > since]
    md = [f"# Acerbis – týždenný report {today.isoformat()}", ""]
    groups: dict[str, list[str]] = {}
    for e in events:
        groups.setdefault(e["event"], []).append(e["code"])
    md.append("## Posledných 7 dní")
    if groups:
        md += [f"- **{k}** ({len(v)}): {lst(v)}" for k, v in sorted(groups.items())]
    else:
        md.append("- žiadne novinky ani naskladnenia")
    watch = state.get("watch", {})
    md += ["", f"## Sledované novinky – dodávateľ ich ešte nemá ({len(watch)})",
           f"Na webe majú „{on_req}“, každý deň sa kontroluje acerbis4you.com."]
    md += [f"- `{v}` od {w.get('since', '?')}" for v, w in sorted(watch.items(), key=lambda x: x[1].get("since", ""))] or ["- žiadne"]
    cats = [r for r in report if r.get("category")]
    waiting = [c for r in cats for c in r.get("waiting_price", [])]
    wvar = [c for r in cats for c in r.get("waiting_price_variants", [])]
    md += ["", f"## Bez ceny na www.acerbis.com ({len(waiting)} produktov, {len(wvar)} farieb existujúcich produktov)",
           "Len informácia – na fullgas.shop sa pridajú samé, keď Acerbis zverejní cenu."]
    if waiting:
        md.append(f"- produkty: {lst(waiting)}")
    if wvar:
        md.append(f"- farby: {lst(wvar)}")
    errs = [f"- {r.get('category', '')}: {r['error']}" for r in report if r.get("error")]
    errs += [f"- {r['category']}: ceny z acerbis.com – {r['web_prices_error']}" for r in cats if r.get("web_prices_error")]
    errs += [f"- {r['category']}: preskočené (nemigrované farby): {lst(r['skipped_not_migrated'])}"
             for r in cats if r.get("skipped_not_migrated")]
    sup = next((r["supplier_stock"] for r in report if "supplier_stock" in r), {})
    if sup.get("error"):
        errs.append(f"- acerbis4you.com: {sup['error']}")
    md += ["", "## Chyby a upozornenia posledného behu"] + (errs or ["- žiadne"])
    return "\n".join(md) + "\n"


# ---------------------------------------------------------------- štvrťročná kontrola
def shop_acerbis(xml_bytes: bytes) -> dict[str, dict]:
    """kód -> {name, availability, variant} pre všetky produkty/varianty z exportu (výrobca ACERBIS)."""
    out: dict[str, dict] = {}
    for it in ET.fromstring(xml_bytes).iter("SHOPITEM"):
        name = (it.findtext("NAME") or "").strip()
        vis = (it.findtext("VISIBILITY") or "").strip()
        variants = list(it.iter("VARIANT"))
        if not variants:
            code = (it.findtext("CODE") or "").strip()
            if code:
                out[code] = {"name": name, "visibility": vis,
                             "availability": (it.findtext("AVAILABILITY_OUT_OF_STOCK") or "").strip()}
        for v in variants:
            code = (v.findtext("CODE") or "").strip()
            if code:
                out[code] = {"name": name, "visibility": vis,
                             "availability": (v.findtext("AVAILABILITY_OUT_OF_STOCK")
                                              or it.findtext("AVAILABILITY_OUT_OF_STOCK") or "").strip()}
    return out


def classify(shop: dict[str, dict], stock: set[str], web: dict[str, str], acfg: dict) -> dict:
    on_req, sup = acfg["availability_on_request"], acfg["availability_supplier_stock"]
    res = {"supplier_stock": [], "on_request": [], "not_found": [], "other_code": [], "proposal": {}}
    for code, info in sorted(shop.items()):
        if not CODE_RE.match(code):
            res["other_code"].append(code)
            continue
        if code in stock:
            res["supplier_stock"].append(code)
            want = sup
        elif code in web or code.split(".")[0] in web:
            res["on_request"].append(code)       # Acerbis ho stále predáva, dodávateľ ho práve nemá
            want = on_req
        else:
            res["not_found"].append(code)        # ani u dodávateľa, ani na acerbis.com (v sledovaných kategóriách)
            want = on_req
        if info["availability"] != want:
            res["proposal"][code] = {"from": info["availability"], "to": want, "name": info["name"]}
    return res


def quarterly_md(res: dict, total: int, today: date, on_req: str = "Momentálne nedostupné") -> str:
    md = [f"# Acerbis – štvrťročná kontrola {today.isoformat()}", "",
          f"Produkty/varianty ACERBIS vo fullgas.shop: **{total}**. Nič sa nezmenilo – toto je návrh na schválenie.", "",
          "| Skupina | Počet | Návrh |", "|---|---:|---|",
          f"| Skladom u dodávateľa (acerbis4you.com) | {len(res['supplier_stock'])} | Dostupnosť 5-7 dní |",
          f"| U dodávateľa nie je, Acerbis ho predáva (acerbis.com) | {len(res['on_request'])} | {on_req} |",
          f"| Nie je u dodávateľa ani na acerbis.com* | {len(res['not_found'])} | {on_req}, zvážiť zmazanie + 301 |",
          f"| Iný formát kódu (nedá sa overiť) | {len(res['other_code'])} | ručne |",
          "", "*acerbis.com sa kontroluje len v kategóriách nastavených v config.yaml – pri ostatných to neznamená, "
          "že výrobok skončil.", "",
          f"## Zmeny dostupnosti oproti dnešku ({len(res['proposal'])})"]
    for code, p in list(res["proposal"].items())[:300]:
        md.append(f"- `{code}` {p['name'][:70]}: {p['from'] or '–'} → **{p['to']}**")
    if len(res["proposal"]) > 300:
        md.append(f"- … a ďalších {len(res['proposal']) - 300} (celý zoznam v acerbis-kontrola.json)")
    md += ["", f"## Kandidáti na kontrolu / zmazanie ({len(res['not_found'])})", lst(res["not_found"], 400) or "- žiadni",
           "", f"## Iný formát kódu ({len(res['other_code'])})", lst(res["other_code"], 200) or "- žiadne"]
    return "\n".join(md) + "\n"


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    acfg = yaml.safe_load((ROOT / "config.yaml").read_text("utf-8"))["acerbis"]
    state = load(CACHE_DIR / "acerbis_state.json", {})
    OUT_DIR.mkdir(exist_ok=True)
    today = date.today()
    if cmd == "weekly":
        report = load(OUT_DIR / "acerbis-report.json", [])
        (OUT_DIR / "acerbis-tyzden.md").write_text(weekly(state, report, today, acfg["availability_on_request"]), "utf-8")
        return 0
    if cmd == "quarterly":
        url = os.environ.get("SHOPTET_EXPORT_URL", "")
        if not url:
            print("chýba SHOPTET_EXPORT_URL")
            return 1
        sep = "&" if "?" in url else "?"
        try:
            r = requests.get(f"{url}{sep}manufacturerId={acfg['shoptet_manufacturer_id']}", timeout=300)
            r.raise_for_status()
            shop = shop_acerbis(r.content)
            stock = a4y_in_stock([c for c in shop if CODE_RE.match(c)])
        except Exception as e:
            print(f"Kontrola zlyhala: {safe_err(e)}")
            return 1
        web = load(CACHE_DIR / "acerbis_prices.json", {}).get("prices", {})
        res = classify(shop, stock, web, acfg)
        (OUT_DIR / "acerbis-kontrola.md").write_text(quarterly_md(res, len(shop), today, acfg["availability_on_request"]), "utf-8")
        (OUT_DIR / "acerbis-kontrola.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
