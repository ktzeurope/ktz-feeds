"""Porovnanie GitHub YCF feedu (feeds/ycf.py) s výstupom Mergado projektu YCF new – vetva ycf-dev.

Výsledok: reports/ycf-compare.json (súhrn rozdielov + príklady), cache/ycf-slovnik.json (preklady krátkych
textov prevzaté z výstupu Mergada, rovnako ako translate.py preberá preklady popisov).
"""
from __future__ import annotations

import collections
import json
import os
from pathlib import Path

import requests

from feeds import ycf

API = "https://api.mergado.com"
PROJECT = 336669
ROOT = Path(__file__).resolve().parent.parent
REP = ROOT / "reports"
FIELDS = ["CODE", "NAME", "SHORT_DESCRIPTION", "DESCRIPTION", "MANUFACTURER", "SUPPLIER", "IMAGES", "TEXT_PROPERTIES",
          "INFORMATION_PARAMETERS", "EAN", "STANDARD_PRICE", "PRICE_VAT", "AVAILABILITY_OUT_OF_STOCK", "IMAGE_REF", "hidden"]


def api_products(auth):
    out, off = [], 0
    while True:
        j = requests.get(f"{API}/projects/{PROJECT}/products/", params={"limit": 100, "offset": off},
                         headers=auth, timeout=120).json()
        b = j.get("data", [])
        out += b
        off += len(b)
        if not b or off >= j.get("total_results", 0):
            return out


def _v(nodes, key="value"):
    return (nodes[0].get(key) or "") if nodes else ""


def _sub(els, name):
    n = els.get(name) or []
    return (n[0].get("elements") or {}) if n else {}


def mg_norm(p):
    """Výstup Mergada (API) -> rovnaká štruktúra ako ycf.normalize."""
    e = (p.get("data") or {}).get("elements") or {}
    imgs = []
    for i in _sub(e, "IMAGES").get("IMAGE", []):
        imgs.append([i.get("value"), ((i.get("attributes") or {}).get("description") or {}).get("value")])

    def plist(container, item, multi):
        out = []
        for x in _sub(e, container).get(item, []):
            el = x.get("elements") or {}
            n = _v(el.get("NAME"))
            vals = [v.get("value") or "" for v in el.get("VALUE", [])]
            out.append([n, vals if multi else (vals[0] if vals else "")])
        return out

    r = {k: _v(e.get(k)) for k in ("CODE", "NAME", "SHORT_DESCRIPTION", "DESCRIPTION", "MANUFACTURER", "SUPPLIER", "EAN",
                                     "STANDARD_PRICE", "PRICE_VAT", "AVAILABILITY_OUT_OF_STOCK", "IMAGE_REF")}
    r["IMAGES"] = imgs
    r["TEXT_PROPERTIES"] = plist("TEXT_PROPERTIES", "TEXT_PROPERTY", False)
    r["INFORMATION_PARAMETERS"] = plist("INFORMATION_PARAMETERS", "INFORMATION_PARAMETER", True)
    r["hidden"] = bool(p.get("is_hidden"))
    return r


def short(x, n=300):
    s = json.dumps(x, ensure_ascii=False) if not isinstance(x, str) else x
    return s if len(s) <= n else s[:n] + "…"


def seed_slovnik(mine, mg, old):
    """Preklady krátkych textov z výstupu Mergada: len jednoznačné páry (rovnaký zdroj -> rovnaký cieľ)."""
    pairs = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    for m, g in zip(mine, mg):
        mi, gi = m["INFORMATION_PARAMETERS"], g["INFORMATION_PARAMETERS"]
        if len(mi) == len(gi):
            for (mn, mv), (gn, gv) in zip(mi, gi):
                pairs["info_name"][mn][gn] += 1
                if len(mv) == len(gv):
                    for a, b in zip(mv, gv):
                        pairs["info_value"][a][b] += 1
        mt, gt = m["TEXT_PROPERTIES"], g["TEXT_PROPERTIES"]
        if len(mt) == len(gt):
            for (mn, mv), (gn, gv) in zip(mt, gt):
                pairs["param_name"][mn][gn] += 1
                pairs["param_value"][mv][gv] += 1
    sl, conflicts = {k: dict(v) for k, v in old.items()}, []
    for kind, d in pairs.items():
        for src, cnt in d.items():
            if len(cnt) == 1:
                dst = next(iter(cnt))
                if dst != src:
                    sl.setdefault(kind, {})[src] = dst
            else:
                conflicts.append({"druh": kind, "zdroj": src, "ciele": dict(cnt.most_common(5))})
    return sl, conflicts


def main():
    auth = {"Authorization": "Bearer " + os.environ["MERGADO_TOKEN"]}
    proj = requests.get(f"{API}/projects/{PROJECT}/", headers=auth, timeout=60).json()
    r = requests.get(proj["url"], timeout=300)
    r.raise_for_status()
    items = ycf.parse_supplier(r.content)
    tr = ycf.load_json(ycf.CACHE_DIR / "ycf.json")
    sl_path = ycf.CACHE_DIR / "ycf-slovnik.json"
    sl_old = ycf.load_json(sl_path)
    prods = api_products(auth)
    mg = {}
    manual = []
    for p in prods:
        n = mg_norm(p)
        mg[n["CODE"]] = n
        if p.get("manual_changes"):
            manual.append({"code": n["CODE"], "zmeny": short(p["manual_changes"], 400)})

    # 1) bez slovníka -> prevziať preklady krátkych textov z Mergada, 2) so slovníkom -> porovnanie
    raw = [ycf.normalize(o) for o in ycf.build(items, tr, {})]
    pm, pg = [], []
    for x in raw:
        if x["CODE"] in mg:
            pm.append(x)
            pg.append(mg[x["CODE"]])
    sl, conflicts = seed_slovnik(pm, pg, sl_old)
    sl_path.write_text(json.dumps(sl, ensure_ascii=False, indent=1, sort_keys=True), "utf-8")
    mine = {x["CODE"]: x for x in (ycf.normalize(o) for o in ycf.build(items, tr, sl))}

    diff = collections.Counter()
    examples = collections.defaultdict(list)
    same_all = 0
    common = [c for c in mine if c in mg]
    for c in common:
        a, b = mine[c], mg[c]
        ok = True
        for f in FIELDS:
            if a[f] != b[f]:
                ok = False
                diff[f] += 1
                vis = "skrytý" if (a["hidden"] and b["hidden"]) else "viditeľný"
                diff[f + " (" + vis + ")"] += 1
                if len(examples[f]) < 12 and not (a["hidden"] and b["hidden"]):
                    examples[f].append({"code": c, "github": short(a[f]), "mergado": short(b[f])})
        same_all += ok
    vis_mg = sum(1 for x in mg.values() if not x["hidden"])
    vis_me = sum(1 for x in mine.values() if not x["hidden"])
    rep = {
        "dodavatel_polozky": len(items), "mergado_polozky": len(mg), "spolocne": len(common),
        "len_github": sorted(set(mine) - set(mg))[:50], "len_mergado": sorted(set(mg) - set(mine))[:50],
        "viditelne_mergado": vis_mg, "viditelne_github": vis_me,
        "uplne_zhodne": same_all, "rozdiely_podla_pola": dict(diff.most_common()),
        "priklady": examples, "rucne_zmeny_v_mergade": manual, "slovnik_konflikty": conflicts[:40],
        "slovnik_pocty": {k: len(v) for k, v in sl.items()},
        "preklad_chyba_nazov": sum(1 for s in items if ycf.h(s["name"]) not in tr),
    }
    REP.mkdir(exist_ok=True)
    (REP / "ycf-compare.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: v for k, v in rep.items() if k not in ("priklady",)}, ensure_ascii=False)[:3000])


if __name__ == "__main__":
    main()
