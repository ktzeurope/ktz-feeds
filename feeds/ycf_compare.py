"""Porovnanie GitHub YCF feedu (finálna verzia 27. 12. 2026) (feeds/ycf.py) s výstupom Mergado projektu YCF new – od 28. 12. 2026 v hlavnej vetve (main), beží v každom behu feeds.yml.

Výsledok: reports/ycf-compare.json (súhrn rozdielov + príklady), cache/ycf-slovnik.json (preklady krátkych
textov prevzaté z výstupu Mergada, rovnako ako translate.py preberá preklady popisov).
"""
from __future__ import annotations

import collections
import copy
import xml.etree.ElementTree as ET
import json
from pathlib import Path

import requests

from feeds import ycf, ycf_mergado

ROOT = Path(__file__).resolve().parent.parent
REP = ROOT / "reports"
FIELDS = ["CODE", "NAME", "SHORT_DESCRIPTION", "DESCRIPTION", "MANUFACTURER", "SUPPLIER", "IMAGES", "TEXT_PROPERTIES",
          "INFORMATION_PARAMETERS", "EAN", "STANDARD_PRICE", "PRICE_VAT", "AVAILABILITY_OUT_OF_STOCK", "IMAGE_REF", "hidden"]


def mg_feed(xml_bytes):
    """Výstupný feed Mergada (to, čo dnes importuje Shoptet) -> rovnaká štruktúra ako ycf.normalize."""
    root = ET.fromstring(xml_bytes)
    out, tags, sample = {}, collections.Counter(), None
    for si in root.iter("SHOPITEM"):
        for ch in si:
            tags[ch.tag] += 1
        if sample is None:
            x = copy.deepcopy(si)
            for t in ("DESCRIPTION", "SHORT_DESCRIPTION"):
                for e in x.findall(t):
                    e.text = "…"
            sample = ET.tostring(x, encoding="unicode")[:4000]
        t = lambda tag: (si.findtext(tag) or "").strip()
        r = {k: t(k) for k in ("CODE", "NAME", "SHORT_DESCRIPTION", "DESCRIPTION", "MANUFACTURER", "SUPPLIER", "EAN",
                               "STANDARD_PRICE", "PRICE_VAT", "AVAILABILITY_OUT_OF_STOCK", "IMAGE_REF")}
        r["IMAGES"] = [[(i.text or "").strip() or None, i.get("description")] for i in si.findall("IMAGES/IMAGE")]
        r["TEXT_PROPERTIES"] = [[(p.findtext("NAME") or "").strip(), (p.findtext("VALUE") or "").strip()]
                                for p in si.findall("TEXT_PROPERTIES/TEXT_PROPERTY")]
        r["INFORMATION_PARAMETERS"] = [[(p.findtext("NAME") or "").strip(), [(v.text or "").strip() for v in p.findall("VALUE")]]
                                       for p in si.findall("INFORMATION_PARAMETERS/INFORMATION_PARAMETER")]
        r["hidden"] = False
        out[r["CODE"]] = r
    return out, dict(tags), sample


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
            if len(cnt) == 1:            # aj nezmenené (src == dst), aby sa známe texty znova neprekladali
                sl.setdefault(kind, {})[src] = next(iter(cnt))
            else:
                conflicts.append({"druh": kind, "zdroj": src, "ciele": dict(cnt.most_common(5))})
    return sl, conflicts


def main():
    proj, prods = ycf_mergado.load()
    items = ycf.parse_supplier(ycf.load_supplier())
    tr = ycf.load_json(ycf.CACHE_DIR / "ycf.json")
    sl_path = ycf.CACHE_DIR / "ycf-slovnik.json"
    sl_old = ycf.load_json(sl_path)
    rf = requests.get(f"https://feeds.mergado.com/{proj['slug']}.xml", timeout=300)
    rf.raise_for_status()
    mg, mg_tags, mg_sample = mg_feed(rf.content)
    manual = []
    # ručne písané texty motoriek v Mergade (manual changes) -> zamraziť do cache/ycf-texty.json
    bikes_codes = {"Y_" + s["code"] for s in items if ycf.contains(s["default_category"], "MOTORKY YCF")}
    texty = {c: {"DESCRIPTION": mg[c]["DESCRIPTION"], "SHORT_DESCRIPTION": mg[c]["SHORT_DESCRIPTION"]}
             for c in bikes_codes if c in mg}
    (ycf.CACHE_DIR / "ycf-texty.json").write_text(json.dumps(texty, ensure_ascii=False, indent=1, sort_keys=True), "utf-8")

    approved = dict(ycf.VYLEPSENIA)
    for k in ycf.VYLEPSENIA:              # porovnanie zhody: všetky vylepšenia vypnuté = presne ako Mergado
        ycf.VYLEPSENIA[k] = False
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

    src_by_code = {"Y_" + s["code"]: s for s in items}
    diff = collections.Counter()
    examples = collections.defaultdict(list)
    same_all = 0
    common = [c for c in mine if c in mg]
    for c in common:
        mine[c] = dict(mine[c])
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
                    ex = {"code": c, "github": short(a[f]), "mergado": short(b[f])}
                    if isinstance(a[f], str) and isinstance(b[f], str):
                        k = next((i for i, (x, y) in enumerate(zip(a[f], b[f])) if x != y), min(len(a[f]), len(b[f])))
                        ex["miesto"] = {"poz": k, "dlzka": [len(a[f]), len(b[f])],
                                        "github": a[f][max(0, k - 80):k + 160], "mergado": b[f][max(0, k - 80):k + 160]}
                    if isinstance(a[f], list) and isinstance(b[f], list):
                        ex["rozdiel"] = [{"poz": i, "github": short(x, 200), "mergado": short(y, 200)}
                                         for i, (x, y) in enumerate(zip(a[f] + [None] * 20, b[f] + [None] * 20))
                                         if x != y][:4]
                    s = src_by_code.get(c)
                    if s:
                        ex["vstup"] = {"default_category": s["default_category"], "categories": s["categories"][:4],
                                       "name": s["name"], "stock": s["stock"], "info": s["info"][:6],
                                       "params": s["params"][:4], "images": len(s["images"])}
                    examples[f].append(ex)
        same_all += ok
    vis_mg = sum(1 for x in mg.values() if not x["hidden"])
    vis_me = sum(1 for x in mine.values() if not x["hidden"])
    rep = {
        "dodavatel_polozky": len(items), "mergado_polozky": len(mg), "spolocne": len(common),
        "len_github_viditelne": sorted(c for c in mine if c not in mg and not mine[c]["hidden"])[:60],
        "len_github_viditelne_pocet": sum(1 for c in mine if c not in mg and not mine[c]["hidden"]),
        "len_mergado": sorted(set(mg) - set(mine))[:60],
        "viditelne_mergado": vis_mg, "viditelne_github": vis_me,
        "uplne_zhodne": same_all, "rozdiely_podla_pola": dict(diff.most_common()),
        "priklady": examples, "rucne_zmeny_v_mergade": manual, "slovnik_konflikty": conflicts[:40],
        "slovnik_pocty": {k: len(v) for k, v in sl.items()},
        "preklad_chyba_nazov": sum(1 for s in items if ycf.h(s["name"]) not in tr),
    }
    # dopad schválených vylepšení oproti Mergadu
    ycf.VYLEPSENIA.update(approved)
    imp_objs = ycf.build(items, tr, sl)
    imp = {x["CODE"]: x for x in (ycf.normalize(o) for o in imp_objs)}
    reason = {"Y_" + s["code"]: o.get("hidden_reason", "") for s, o in zip(items, imp_objs)}
    srcmap = {"Y_" + s["code"]: s for s in items}
    newly_hidden = [c for c in imp if imp[c]["hidden"] and not mine[c]["hidden"]]
    cat_hidden = collections.Counter(srcmap[c]["categories"][0] if srcmap[c]["categories"] else "(bez kategórie)" for c in newly_hidden)
    imp_diff = collections.Counter()
    for c in imp:
        if not imp[c]["hidden"] and not mine[c]["hidden"]:
            for f in FIELDS:
                if imp[c][f] != mine[c][f]:
                    imp_diff[f] += 1
    vis_imp = [x for x in imp.values() if not x["hidden"]]
    kat_fill = [(srcmap[c]["name"], o.get("kat_doplnena")) for c, o in ((("Y_" + s["code"]), o) for s, o in zip(items, imp_objs))
                if o.get("kat_doplnena") and not o["hidden"]]
    # presnosť tabuľky kategória dodávateľa -> Kategória na produktoch, ktoré ju v Shoptete ručne majú
    ok = tot = 0
    for s_ in items:
        d = ycf.SHOP.get("Y_" + s_["code"])
        man = [v for v in (d or {}).get("kat", []) if v not in ycf.FEED_KATEGORIE]
        if man and s_["default_category"] in ycf.KAT_PODLA_KATEGORIE:
            tot += 1
            ok += ycf.KAT_PODLA_KATEGORIE[s_["default_category"]] in man
    rep["shoptet_filtre"] = {
        "shoptet_ycf_produktov": len(ycf.SHOP),
        "kategoria_doplnena": len(kat_fill), "kategoria_priklady": kat_fill[:40],
        "kategoria_tabulka_presnost": f"{ok}/{tot}",
        "model_doplneny": sum(1 for o in imp_objs if o.get("model_doplneny") and not o["hidden"]),
        "model_chyba_viditelne": sum(1 for s_, o in zip(items, imp_objs) if not o["hidden"]
                                     and not (ycf.SHOP.get("Y_" + s_["code"]) or {}).get("model") and not o.get("model_doplneny")
                                     and not ycf.contains(s_["default_category"], "MOTORKY")),
        "vyrobca_doplneny": collections.Counter(imp[c]["MANUFACTURER"] for c in imp if not imp[c]["hidden"]
                                                and not mine[c]["MANUFACTURER"]),
    }
    rep["vylepsenia"] = {
        "zapnute": approved,
        "skryte_navyse": len(newly_hidden),
        "skryte_navyse_podla_kategorie": dict(cat_hidden.most_common()),
        "skryte_navyse_nazvy": [srcmap[c]["name"] for c in newly_hidden][:80],
        "zmenene_polia": dict(imp_diff),
        "vo_feede_po_vylepseniach": len(vis_imp),
        "zaruka_3_roky": sum(1 for x in vis_imp if x["WARRANTY"]),
        "zaruka_nazvy": sorted(x["NAME"] for x in vis_imp if x["WARRANTY"])[:60],
        "bicykel_zostalo": [x["NAME"] for x in vis_imp if "bicyk" in x["NAME"].lower()][:10],
        "bicykel_popis_zostalo": sum("bicyk" in (x["DESCRIPTION"] + x["SHORT_DESCRIPTION"]).lower() for x in vis_imp),
        "prazdne_obrazky": 0 if ycf.VYLEPSENIA["obrazky_bez_prazdnych"] else sum(sum(1 for u, d in x["IMAGES"] if not u) for x in vis_imp),
        "cz_predajcovia_zostalo": [x["CODE"] for x in vis_imp if "ycf-riding.cz" in x["DESCRIPTION"] or "motoquadshop" in x["DESCRIPTION"]],
    }
    kat = collections.Counter()
    for x in vis_imp:
        cs = srcmap[x["CODE"]]["categories"]
        kat[(cs[0] if cs else "(bez kategórie)").split(">")[0].strip() + " > " + ((cs[0].split(">")[1].strip()) if cs and ">" in cs[0] else "")] += 1
    rep["kategorie_dodavatela_vo_feede"] = dict(kat.most_common(60))
    rep["bez_vyrobcu_zoznam"] = [[x["CODE"], x["NAME"], (srcmap[x["CODE"]]["categories"] or [""])[0]]
                                 for x in vis_imp if not x["MANUFACTURER"]][:120]
    _ = reason
    # merania pre ďalšie návrhy (filtre / parametre) – nič nemenia
    import re
    MODELS = [("BIGY", r"\bBIGY\b"), ("PILOT", r"\bPILOT\b"), ("START", r"\bSTART|\bŠTART"), ("LITE", r"\bLITE\b"),
              ("SM", r"\bSM\b"), ("50", r"\b50A\b|\b50 ?A\b"), ("GP", r"\bGP\b"), ("FACTORY", r"\bFACTORY\b"),
              ("MINI", r"\bMINI\b")]
    parts = [x for x in vis_imp if not srcmap[x["CODE"]]["default_category"].startswith("MOTORKY")]
    mod_hits = collections.Counter()
    mod_none, mod_multi = [], []
    for x in parts:
        nm = srcmap[x["CODE"]]["name"]
        found = [m for m, rx in MODELS if re.search(rx, nm, re.I)]
        for m in found:
            mod_hits[m] += 1
        if not found:
            mod_none.append(nm)
        elif len(found) > 2:
            mod_multi.append(nm)
    tyres = [x for x in vis_imp if re.search(r"pneu|duš|duse", srcmap[x["CODE"]]["default_category"] + " " + srcmap[x["CODE"]]["name"], re.I)]
    tyre_size = [srcmap[x["CODE"]]["name"] for x in tyres if re.search(r"\b\d{1,2}[\"”']|-\s?1[0-9]\b|\b1[0-9]\s?(palc|\")", srcmap[x["CODE"]]["name"])]
    zuby = collections.Counter(v for x in vis_imp for n, vals in x["INFORMATION_PARAMETERS"] if n == "Počet zubov" for v in vals)
    rep["merania"] = {
        "diely_viditelne": len(parts),
        "pre_model_najdeny": len(parts) - len(mod_none),
        "pre_model_podla_modelu": dict(mod_hits.most_common()),
        "pre_model_viac_ako_2": len(mod_multi), "pre_model_viac_priklady": mod_multi[:10],
        "pre_model_nenajdeny_priklady": mod_none[:25],
        "hmotnost_vyplnena": sum(1 for x in vis_imp if ycf.num(srcmap[x["CODE"]].get("weight"))),
        "rozmery_vyplnene": sum(1 for x in vis_imp if ycf.num(srcmap[x["CODE"]].get("depth"))),
        "atypicka_doprava": sum(1 for x in vis_imp if srcmap[x["CODE"]].get("atyp") == "1"),
        "farba_variant": sum(1 for x in vis_imp if any(n == "Farba" for n, _ in x["TEXT_PROPERTIES"])),
        "pneu_duse": len(tyres), "pneu_duse_s_rozmerom_v_nazve": len(tyre_size), "pneu_priklady": tyre_size[:10],
        "pocet_zubov_hodnoty": dict(zuby.most_common(25)),
    }
    # kontrola zápisu XML: môj ycf.xml prečítaný rovnako ako feed Mergada
    ycf.VYLEPSENIA["obrazky_bez_prazdnych"] = False
    my_xml, _, _ = mg_feed(ycf.to_xml(list(mine.values())).encode("utf-8"))
    ycf.VYLEPSENIA.update(approved)
    xml_diff = collections.Counter()
    xml_ex = []
    for c, b in mg.items():
        a = my_xml.get(c)
        if a is None:
            xml_diff["chyba_v_mojom_xml"] += 1
            continue
        for f in FIELDS:
            if a[f] != b[f]:
                xml_diff[f] += 1
                if len(xml_ex) < 6:
                    xml_ex.append({"code": c, "pole": f, "github": short(a[f], 200), "mergado": short(b[f], 200)})
    rep["xml_rozdiely"] = dict(xml_diff)
    rep["xml_priklady"] = xml_ex
    vis = [x for x in mine.values() if not x["hidden"]]
    srcs = {"Y_" + s["code"]: s for s in items}
    bikes = [x for x in vis if "MOTORKY YCF > PITBIKE YCF" in srcs[x["CODE"]]["categories"]]
    rep["analyza"] = {
        "nazov_bicykel": sum("bicykel" in x["NAME"].lower() for x in vis),
        "nazov_bicykel_priklady": [x["NAME"] for x in vis if "bicykel" in x["NAME"].lower()][:8],
        "popis_bicykel": sum("bicykel" in (x["DESCRIPTION"] + x["SHORT_DESCRIPTION"]).lower() for x in vis),
        "prazdne_obrazky": sum(sum(1 for u, d in x["IMAGES"] if not u) for x in vis),
        "duplicitne_obrazky_produkty": sum(1 for x in vis if len([u for u, d in x["IMAGES"] if u]) != len({u for u, d in x["IMAGES"] if u})),
        "popis_odkaz_na_cz_predajcov": [x["CODE"] for x in vis if "ycf-riding.cz/dealers" in x["DESCRIPTION"] or "motoquadshop" in x["DESCRIPTION"]][:20],
        "nazov_konci_medzerou": sum(x["NAME"] != x["NAME"].strip() for x in vis),
        "motorky_viditelne": len(bikes),
        "motorky_cena_22": [(x["CODE"], x["PRICE_VAT"], srcs[x["CODE"]]["price_vat"], srcs[x["CODE"]]["stock"]) for x in bikes
                            if (ycf.num(srcs[x["CODE"]]["stock"]) or 0) < 1][:30],
        "bez_vyrobcu": sum(1 for x in vis if not x["MANUFACTURER"]),
        "nepreklad_parametre": sorted({n for x in vis for n, _ in x["INFORMATION_PARAMETERS"] + x["TEXT_PROPERTIES"]
                                       if any(ch in n for ch in "ěřůĚŘŮ")})[:30],
    }
    rep["mergado_tagy"] = mg_tags
    rep["mergado_vzorka_xml"] = mg_sample
    REP.mkdir(exist_ok=True)
    (REP / "ycf-compare.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), "utf-8")
    pub = ROOT / "public"                 # na GitHub Pages: public/ycf-porovnanie.json (28. 12. 2026)
    pub.mkdir(exist_ok=True)
    (pub / "ycf-porovnanie.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: v for k, v in rep.items() if k not in ("priklady",)}, ensure_ascii=False)[:3000])


if __name__ == "__main__":
    main()
