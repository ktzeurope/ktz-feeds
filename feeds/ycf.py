"""YCF (ycf-shop.cz / DALFOS) -> fullgas.shop bez Mergada.

Náhrada Mergado projektu „YCF new“ (336669): stiahne feed dodávateľa (Shoptet CZ, varianty vo VARIANTS),
rozbalí varianty na samostatné položky, aplikuje rovnaké úpravy ako aktívne pravidlá v Mergade
(poradie podľa priority v Mergade, čísla v komentároch = priorita pravidla) a zapíše public/ycf.xml
pre Shoptet automatický import #73.

Preklady CS -> SK: názov a popisy z cache/ycf.json (rovnaká cache ako feeds/translate.py),
krátke texty (názvy a hodnoty parametrov) zo slovníka cache/ycf-slovnik.json.
"""
from __future__ import annotations

import copy
import os
import hashlib
import html
import json
import math
import re
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"

IMG_ALT_SLOTS = 13          # pravidlo 40: alt texty pre obrázky 1–13

# Záruka 3 roky len na celé motorky YCF / Sunday / elektro pitbike YCF (Filip 25. 12. 2026)
WARRANTY = {"name_match": r"^(PITBIKE (YCF|SUNDAY)\b|Elektro pitbike YCF\b)",
            "name_exclude": r"odrážadl|\bMINI\b|bez motora|karburát|podložk|príslušenstv",
            "warranty": "3 roky", "appendix": "#GIFTS#predĺžená záruka na 3 roky"}

# Vylepšenia oproti Mergadu – zapínajú sa až po odsúhlasení (False = výstup presne ako Mergado)
VYLEPSENIA = {
    "obrazky_bez_prazdnych": False,     # Mergado posiela ku každému produktu prázdne <IMAGE> do počtu 13
    "obrazky_bez_duplicit": False,      # fotka variantu presunutá dopredu ostáva aj na konci
    "cena_motorky_vzdy_23": False,      # motorka bez skladu má cenu /22 (vyššiu), so skladom /23 zaokrúhlenú na desiatky
    "koleso_nie_bicykel": False,        # Google preložil „kolo“ ako „bicykel“, „převodovka“ ako „prenos“ (GLOSAR)
    "packy_presne": False,              # „Kategória: Páčky“ dostávajú aj stupačky (Mergado ignoruje dĺžne)
    "popis_bez_cz_predajcov": False,    # odstavec „vypredaný, popýtať u predajcov“ s odkazmi na CZ obchody
    "skryt_oblecenie": False,           # prilby, oblečenie, BMX a podobné nemoto veci sa neposielajú
    "logistika": False,                 # hmotnosť a rozmery od dodávateľa; atypická doprava len celé motorky
    "priemer_z_kategorie": False,       # pneu/kolesá: Priemer aj z kategórie dodávateľa „Pneu 12"“
    "texty_rucne": False,               # ručne písané texty z Mergada (motorky) – cache/ycf-texty.json
    "vyrobca_doplnit": False,           # prázdny výrobca: značka z názvu (Silkolene, Gibson…), inak YCF
    "kategoria_shoptet": False,         # filter Kategória pre nové produkty a opravu „Páčky“ na stupačkách (zo Shoptet exportu)
    "model_zo_surodencov": False,       # filter Pre YCF model pre nové farby/varianty – skopírovať z iného variantu
}
# Filip 25. 12. 2026: zapnuté 2 (CZ predajcovia), 3 (preklady), 6 (obrázky), 5 (oblečenie); ceny ostávajú /22
VYLEPSENIA.update(obrazky_bez_prazdnych=True, obrazky_bez_duplicit=True, koleso_nie_bicykel=True,
                  popis_bez_cz_predajcov=True, skryt_oblecenie=True, packy_presne=True,    # 4: áno (25. 12.)
                  logistika=True, priemer_z_kategorie=True, texty_rucne=True,              # 2, 3, 6 (26. 12.)
                  vyrobca_doplnit=True, kategoria_shoptet=True, model_zo_surodencov=True)  # 1, 5, 7 (26. 12.)

# 7: výrobca podľa názvu, keď ho dodávateľ ani Mergado pravidlo nedoplnia (posledná zhoda vyhrá), inak YCF
VYROBCA_NAZOV = [("silkolene", "Silkolene"), ("gibson", "Gibson"), (r"\bmbf|mbfactory", "MBFactory"),
                 ("zongshen", "Zongshen"), (r"\bdt\b|daytona|\banima\b", "DAYTONA"), (r"^eur\b", "EUR")]
FEED_KATEGORIE = {"Páčky", "Brzdy", "Karburátor"}   # hodnoty, ktoré zapisovalo Mergado pravidlo 5 (nie ručné)
SHOP = {}        # kód -> {"kat": [...], "model": [...]} zo Shoptet exportu (načíta sa v build())
KAT_PODLA_KATEGORIE = {}   # kategória dodávateľa -> najčastejšia ručná hodnota filtra Kategória

# 5: čo sa skryje (kategória dodávateľa / názov, CZ vstup; porovnanie bez veľkosti písmen)
SKRYT_KATEGORIE = ["OBLEČENÍ", "BMX"]
SKRYT_NAZOV = ["přilba", "prilba", "helma", "dres", "kalhoty", "bunda", "mikina", "tričko", "košile", "kombinéza",
               "čepice", "kšiltovka", "rukavice", "deštník", "bmx", "ponožky", "motokrosové brýle", "sluneční brýle",
               "klobouk", "kulich", "triko", "polo"]   # pozor: „Brýle tlumičů“ = diel (držiaky tlmičov), neskrývať


def h(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- načítanie feedu dodávateľa

def _t(el, tag, default=""):
    x = el.find(tag)
    return (x.text or "").strip() if x is not None and x.text else default


def _params(el, path, item, name="NAME", value="VALUE"):
    out = []
    for p in el.findall(path):
        n = _t(p, name)
        vals = [(v.text or "").strip() for v in p.findall(value)]
        out.append([n, vals])
    return out


def parse_supplier(xml_bytes: bytes) -> list[dict]:
    """Shoptet CZ export -> zoznam položiek (variant = samostatná položka, ako Mergado „nonvariant“)."""
    root = ET.fromstring(xml_bytes)
    items = []
    for si in root.iter("SHOPITEM"):
        base = {
            "id": si.get("id", ""),
            "name": _t(si, "NAME"),
            "guid": _t(si, "GUID"),
            "short": _t(si, "SHORT_DESCRIPTION"),
            "desc": _t(si, "DESCRIPTION"),
            "manufacturer": _t(si, "MANUFACTURER"),
            "warranty": _t(si, "WARRANTY"),
            "categories": [(c.text or "").strip() for c in si.findall("CATEGORIES/CATEGORY")],
            "default_category": _t(si, "CATEGORIES/DEFAULT_CATEGORY"),
            "images": [[(i.text or "").strip(), i.get("description")] for i in si.findall("IMAGES/IMAGE")],
            "info": _params(si, "INFORMATION_PARAMETERS/INFORMATION_PARAMETER", None),
            "params": [],
        }
        for k, tag in (("code", "CODE"), ("ean", "EAN"), ("price_vat", "PRICE_VAT"),
                       ("standard_price", "STANDARD_PRICE"), ("stock", "STOCK/AMOUNT"),
                       ("avail_oos", "AVAILABILITY_OUT_OF_STOCK"), ("image_ref", "IMAGE_REF"),
                       ("weight", "LOGISTIC/WEIGHT"), ("depth", "LOGISTIC/DEPTH"), ("width", "LOGISTIC/WIDTH"),
                       ("height", "LOGISTIC/HEIGHT"), ("atyp", "ATYPICAL_PRODUCT/ATYPICAL_SHIPPING")):
            base[k] = _t(si, tag)
        variants = si.findall("VARIANTS/VARIANT")
        if not variants:
            items.append(base)
            continue
        for v in variants:
            it = copy.deepcopy(base)
            it["id"] = v.get("id", it["id"])
            for k, tag in (("code", "CODE"), ("ean", "EAN"), ("price_vat", "PRICE_VAT"),
                           ("standard_price", "STANDARD_PRICE"), ("stock", "STOCK/AMOUNT"),
                           ("avail_oos", "AVAILABILITY_OUT_OF_STOCK"), ("image_ref", "IMAGE_REF"),
                           ("weight", "LOGISTIC/WEIGHT"), ("depth", "LOGISTIC/DEPTH"), ("width", "LOGISTIC/WIDTH"),
                           ("height", "LOGISTIC/HEIGHT"), ("atyp", "ATYPICAL_PRODUCT/ATYPICAL_SHIPPING")):
                if v.find(tag) is not None:
                    it[k] = _t(v, tag)
            it["params"] = [[_t(p, "NAME"), _t(p, "VALUE")] for p in v.findall("PARAMETERS/PARAMETER")]
            items.append(it)
    return items


# ---------------------------------------------------------------- pomocné funkcie pre pravidlá

def info_get(it, name):
    for n, vals in it["info"]:
        if n == name:
            return vals
    return None


def info_first(it, name):
    v = info_get(it, name)
    return v[0] if v else ""


def info_add(it, name, value):
    it["info"].append([name, [value]])


def info_append(it, name, value):
    """VALUE { @@POSITION = @@MAX_POSITION + 1 } – pridá hodnotu, parameter vytvorí, ak chýba."""
    v = info_get(it, name)
    if v is None:
        it["info"].append([name, [value]])
    else:
        v.append(value)


def param_val(params, name):
    for n, v in params:
        if n == name:
            return v
    return ""


def ireplace(s, old, new):
    return re.sub(re.escape(old), lambda m: new, s, flags=re.I)


KEEP = set("čřšž")   # české triedenie v Mergade: č ř š ž sú samostatné písmená, ostatná diakritika sa ignoruje


def fold(s):
    """Mergado CONTAINS: bez ohľadu na veľkosť písmen a dĺžne/čiarky („Stupačky“ obsahuje „Páčky“),
    ale č/ř/š/ž rozlišuje („přilba“ neobsahuje „pŕilba“) – zistené porovnaním s výstupom Mergada 25. 12. 2026."""
    out = []
    for ch in (s or "").lower():
        if ch in KEEP:
            out.append(ch)
        else:
            out.append("".join(c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c)))
    return "".join(out)


def contains(s, sub):
    return fold(sub) in fold(s)


def num(s):
    try:
        return float(str(s).replace(",", ".").replace(" ", ""))
    except ValueError:
        return None


def ceil_to(x, decimals):
    f = 10 ** decimals
    return math.ceil(x * f - 1e-9) / f


def fmt_price(x, decimals):
    if decimals <= 0:
        return str(int(round(x)))
    return f"{x:.{decimals}f}".replace(".", ",")


# ---------------------------------------------------------------- dotazy (výbery) z Mergada

def stock(it):
    return num(it["in"]["stock"])


Q = {
    "vypredane": lambda it: (stock(it) or 0) <= 0,                                         # 7687872
    "skladom": lambda it: it["in"]["price_vat"] != "" and (stock(it) or 0) > 0,            # 7688492
    "pitbike": lambda it: contains(it["in"]["default_category"], "MOTORKY YCF") and (stock(it) or 0) >= 1,  # 7687879
    "bez_vyrobcu": lambda it: it["in"]["manufacturer"] == "",                              # 7707141
    "barva": lambda it: param_val(it["in"]["params"], "Barva") != "",                      # 7707163
    "kolesa": lambda it: contains(it["in"]["default_category"], "kola"),                   # 7707741
    "zuby": lambda it: param_val(it["in"]["params"], "Zuby") != "",                        # 7730897
    "retaz420": lambda it: any(contains(it["in"]["name"], s) for s in ("420 ", "420DX", "420H")),  # 7730900
    "yacco": lambda it: contains(it["in"]["name"], "YACCO"),                               # 7965160
    "nechceme": lambda it: any(contains(it["in"]["name"], s) for s in (
        "číslice", "yacco", "kombinéza", "mikina", "košile", "pŕilba", "tričko", "deštník", "dres", "bmx")),  # 7966000
    "tesnenia": lambda it: param_val(it["in"]["params"], "tesneni") != "",                 # 7968308
    "vypredane_navzdy": lambda it: (stock(it) or 0) <= 0 and it["in"]["avail_oos"] == "Vyprodáno",  # 7988473
    "karburatory": lambda it: contains(it["in"]["default_category"], "Karburátory"),       # 8193663
    "brzdy": lambda it: contains(it["in"]["default_category"], "Brzdové díly") or contains(it["in"]["default_category"], "Brzdové pedály"),  # 8193683
    "odrazadla": lambda it: contains(it["in"]["default_category"], "Díly pro odrážedla"),  # 8193692
    "packy": lambda it: (("Páčky" in it["in"]["default_category"]) if VYLEPSENIA["packy_presne"]
                         else contains(it["in"]["default_category"], "Páčky")),        # 8193705
    "velikost": lambda it: param_val(it["in"]["params"], "Velikost") != "",                # 8355577
    "bez_ceny": lambda it: it["in"]["price_vat"] == "",                                    # 8355578
    "velikost_mm": lambda it: param_val(it["in"]["params"], "Velikost mm") != "",          # 8355579
    "pocet": lambda it: param_val(it["in"]["params"], "počet") != "",                      # 8355580
    "zuby_kolecko": lambda it: param_val(it["in"]["params"], "Zuby kolečko") != "",        # 8355581
    "prumer": lambda it: param_val(it["in"]["params"], "Průměr") != "",                    # 8355582
    "img_variant": lambda it: bool(it["in"]["image_ref"]) and (it["in"]["images"][0][0] if it["in"]["images"] else "") != it["in"]["image_ref"],  # 8355583
    "moto2026": lambda it: it["in"]["code"].startswith("26-") and "MOTORKY YCF > PITBIKE YCF" in it["in"]["categories"],  # 8399370
    "moto2025": lambda it: it["in"]["code"].startswith("25-") and "MOTORKY YCF > PITBIKE YCF" in it["in"]["categories"],  # 8399371
    "akce": lambda it: "MOTORKY YCF > PITBIKE YCF AKCE" in it["in"]["categories"],         # 7987473 (výstup = vstup)
}

# dotazy nad VÝSTUPOM Mergada (search_output) – v Mergade sa vyhodnocujú nad výstupom z predošlého behu
QO = {
    "belray": lambda out: out["manufacturer"] == "Bel-Ray",                                # 7965088
    "s_vekom": lambda out: any(n == "Vek" for n, _ in out["info"]),                        # 8204350
    "s_velkostou": lambda out: info_first(out, "Veľkosť") != "",                           # 7969977
}

# pravidlo 42: parametre motoriek, ktoré dodávateľ neposiela (podľa kódu)
BIKE_PARAMS = {
    "26-50A-LTD": [("Vek", "3-6 rokov"), ("Modelová rada", "50"), ("Motor", "50")],
    "26-START-88SE-LTD": [("Vek", "6-8 rokov"), ("Modelová rada", "START"), ("Motor", "90")],
    "26-START-125SE-LTD": [("Vek", "8-10 rokov"), ("Modelová rada", "START"), ("Motor", "125")],
    "26-PILOT-150-LTD": [("Vek", "10-14 rokov"), ("Modelová rada", "PILOT"), ("Motor", "150")],
    "26-BIGY-150-LTD": [("Vek", "14 a viac rokov"), ("Modelová rada", "BIGY"), ("Motor", "150")],
    "26-SM190-STD": [("Vek", "14 a viac rokov"), ("Modelová rada", "SM"), ("Motor", "190")],
}
BIKE_VEK2 = {"26-START-88SE-LTD": "8-10 rokov", "26-START-125SE-LTD": "10-14 rokov", "26-PILOT-150-LTD": "14 a viac rokov"}  # 43

MANUFACTURERS = [("YCF", "YCF"), ("NGK", "NGK"), ("DAYTONA", "DAYTONA"), ("WAYGOM", "WAYGOM"), ("Bel-Ray", "Bel-Ray"),
                 ("LIQUI MOLY", "Liqui Moly"), ("MITAS", "MITAS"), ("MIKUNI", "Mikuni")]               # 18
WHEELS = [("10”", "R10"), ("10'", "R10"), ("12'", "R12"), ("12\"", "R12"), ("14'", "R14"), ("14\"", "R14"),
          ("16'", "R16"), ("16\"", "R16"), ("17'", "R17"), ("17\"", "R17"), ("19'", "R19"), ("19\"", "R19"),
          ("x19", "R19"), ("Ø 17\"", "R17"), ("Ø 10\"", "R10"), ("Ø 12\"", "R12"), ("Ø 16\"", "R16"),
          ("Ø 19\"", "R19"), ("-12", "R12"), ("-14", "R14"), ("-17", "R17"), ("-10", "R10")]        # 19
MOTOR = [("124", "125"), ("147", "150"), ("187", "190"), ("88", "90")]                              # 23
VEK = [("6-8 let", "6-8 rokov"), ("13-99 let", "14 a viac rokov"), ("8-10 let", "8-10 rokov"),
       ("10-14 let", "10-14 rokov"), ("14 a více let", "14 a viac rokov"), ("10-99 let", "14 a viac rokov"),
       ("od 3 do 5 let", "3-6 rokov"), ("3-6 let", "3-6 rokov"), ("od 6 do 8 let", "6-8 rokov")]   # 31
# ručné úpravy produktov v Mergade (pravidlo 20 „product“) – zistené porovnaním výstupu
MANUAL_INFO = {"6091": {"Motor": ["Elektrické"]}}   # START W88 je elektrická
TEXTY = {}   # načíta sa v build() z cache/ycf-texty.json (ručné texty z Mergada, kód -> polia)
LITE88_PHOTO = "https://www.fullgas.shop/user/documents/upload/pitbike/lite-88s-farebny-2026-bez-log.jpg"


def first_map(value, rows):
    """Hromadné prepisovanie hodnôt v Mergade: riadky sa aplikujú postupne -> vyhrá POSLEDNÝ zodpovedajúci."""
    hit = None
    for a, b in rows:
        if contains(value, a):
            hit = b
    return hit


# ---------------------------------------------------------------- transformácia (= pravidlá Mergada)

def transform(src: dict, tr: dict, slovnik: dict, prev_out: dict | None = None) -> dict:
    """src = položka z parse_supplier, tr = cache prekladov (h(cs) -> sk), slovnik = {druh: {cs: sk}}."""
    it = {"in": src}
    o = copy.deepcopy(src)
    o["info"] = [[n, list(v)] for n, v in src["info"]]
    q = {k: f(it) for k, f in Q.items()}
    qo = {k: (f(prev_out) if prev_out else False) for k, f in QO.items()}

    o["code"] = "Y_" + src["code"]                                                   # 3
    for p in o["info"]:                                                              # 4
        p[0] = ireplace(ireplace(p[0], "Obsah motoru", "Motor"), "Zuby", "Počet zubov")
    adds = []                                                                        # 5
    if q["retaz420"]:
        adds.append(("Typ reťaze", "420"))
    if q["karburatory"]:
        adds.append(("Kategória", "Karburátor"))
    if q["brzdy"]:
        adds.append(("Kategória", "Brzdy"))
    if q["odrazadla"]:
        adds.append(("Modelová rada", "Odrážadlá"))
    if q["packy"]:
        adds.append(("Kategória", "Páčky"))
    if q["zuby"]:
        adds.append(("Počet zubov", param_val(src["params"], "Zuby")))
    for n, v in adds:
        info_add(o, n, v)
    for p in o["info"]:                                                              # 7
        if p[0] == "Počet zubov":
            p[1] = [ireplace(v, "zubov", ".") for v in p[1]]
    if q["skladom"]:                                                                 # 10
        o["avail_oos"] = "Dostupnosť 2-3 dni"
    elif q["vypredane"]:
        o["avail_oos"] = "Dostupnosť 7-14 dní"
    pv = num(src["price_vat"])
    if pv is not None:
        o["standard_price"] = fmt_price(ceil_to(pv / 22, 0), 0)                      # 12
        bike_any = VYLEPSENIA["cena_motorky_vzdy_23"] and contains(src["default_category"], "MOTORKY YCF")
        if q["pitbike"] or bike_any:
            o["standard_price"] = fmt_price(ceil_to(pv / 23, -1), 0)                 # 13
        o["price_vat"] = o["standard_price"]                                         # 15
    else:
        o["standard_price"] = ""
        o["price_vat"] = ""
    for p in o["info"]:                                                              # 17
        if p[0] == "Model YCF":
            p[1] = [ireplace(ireplace(ireplace(ireplace(v, "50A", "50"), "ŠTART", "START"), "MINI 12", "MINI"), "MINI 16", "MINI")
                    for v in p[1]]
    if q["bez_vyrobcu"]:                                                             # 18
        m = first_map(o["name"], MANUFACTURERS)
        if m:
            o["manufacturer"] = m
    if VYLEPSENIA["vyrobca_doplnit"] and not o["manufacturer"]:
        hit = None
        for rx, brand in VYROBCA_NAZOV:
            if re.search(rx, src["name"], re.I):
                hit = brand
        o["manufacturer"] = hit or "YCF"
    if q["kolesa"]:                                                                  # 19
        m = first_map(o["name"], WHEELS)
        if not m and VYLEPSENIA["priemer_z_kategorie"]:
            cm = re.search(r"Pneu (\d{2})\"", " ".join(src["categories"] + [src["default_category"]]))
            m = "R" + cm.group(1) if cm else None
        if m:
            info_append(o, "Priemer", m)
    o["supplier"] = "DALFOS s.r.o."                                                  # 21
    for p in o["info"]:                                                              # 23
        if p[0] == "Motor":
            p[1] = [first_map(v, MOTOR) or v for v in p[1]]
    for p in o["info"]:                                                              # 24
        p[0] = ireplace(p[0], "Model YCF", "Modelová rada")
    # 28: doplnenie do názvu podľa výberov (prvý zodpovedajúci riadok)
    if qo["s_velkostou"]:
        o["name"] = f"{o['name']} veľkosť {info_first(o, 'Veľkosť')}"
    elif q["tesnenia"]:
        o["name"] = f"{o['name']} pre motor {src['params'][0][1] if src['params'] else ''}"
    elif q["zuby"]:
        o["name"] = f"{o['name']} {param_val(src['params'], 'Zuby')}"
    if qo["s_vekom"]:                                                                # 31
        for p in o["info"]:
            if p[0] == "Vek" or slovnik.get("info_name", {}).get(p[0]) == "Vek":
                p[1] = [first_map(v, VEK) or v for v in p[1]]
    # 32: Mergado Translate (krátke texty) -> slovník
    def sl(kind, s):
        if _SPY:
            _SPY(kind, s)
        return slovnik.get(kind, {}).get(s, s)
    for p in o["info"]:
        p[0] = sl("info_name", p[0])
        p[1] = [sl("info_value", v) for v in p[1]]
    o["params"] = [[sl("param_name", n), sl("param_value", v)] for n, v in src["params"]]
    o["text_props"] = [list(p) for p in o["params"]]                                # prevodník formátu
    # 33: preklad názvu a popisov (CSV z cache) – riadok existuje, keď je preložené aspoň jedno pole
    vals = [tr.get(h(t), "") if (t := (src[k] or "").strip()) else "" for k in ("name", "short", "desc")]
    vals[0] = html.unescape(vals[0])
    if any(vals):
        o["name"], o["short"], o["desc"] = vals
    # ručné texty z Mergada (pred opravami prekladov a odstránením CZ predajcov)
    if VYLEPSENIA["texty_rucne"] and o["code"] in TEXTY:
        for k, f in (("desc", "DESCRIPTION"), ("short", "SHORT_DESCRIPTION")):
            if TEXTY[o["code"]].get(f):
                o[k] = TEXTY[o["code"]][f]
    o["name"] = ireplace(ireplace(o["name"], "uchytenie s piatimi dierami Pitbike YCF", "pitbike YCF na 5 dier"),
                         "uchytenie so štyrmi dierami Pitbike YCF", "pitbike YCF na 4 diery")          # 34
    if q["moto2026"]:
        o["name"] += " 2026"                                                         # 34.5
    if q["moto2025"]:
        o["name"] += " 2025"                                                         # 34.75
    if q["moto2026"]:
        o["name"] = re.sub(r"LIMITED 26(.*) 2026$", r"LIMITED 2026\1", o["name"], flags=re.I)   # 34.875
    o["name"] = ireplace(o["name"], " zostavená na predajni", " 2025")              # 34.9375
    tp = lambda n: param_val(o["text_props"], n)
    if q["barva"]:
        o["name"] = f"{o['name']} {tp('Farba')}"                                     # 35
    for p in o["info"]:                                                              # 36
        p[1] = [ireplace(v, "ŠTART", "START") for v in p[1]]
    if q["velikost"]:
        o["name"] = f"{o['name']} veľkosť {tp('Veľkosť')}"                           # 37
    if q["velikost_mm"]:                                                             # 38
        o["name"] = f"{o['name']} {tp('Veľkosť mm')}"
    elif q["pocet"]:
        o["name"] = f"{o['name']} {tp('počet')}"
    elif q["zuby_kolecko"]:
        o["name"] = f"{o['name']} {tp('Zuby koliesko')}"
    elif q["prumer"]:
        o["name"] = f"{o['name']} Ø {tp('Priemer')}"
    imgs = [list(x) for x in o["images"]]
    if q["img_variant"] and imgs:                                                    # 39
        imgs.append([imgs[0][0], None])
        imgs[0][0] = src["image_ref"]
    if src["code"] == "26-LITE88-STD" and imgs:                                      # 39.5
        imgs.append([imgs[0][0], None])
        imgs[0][0] = LITE88_PHOTO
    while len(imgs) < IMG_ALT_SLOTS:                                                 # 40
        imgs.append([None, None])
    for i in range(IMG_ALT_SLOTS):
        imgs[i][1] = o["name"] if i == 0 else f"{o['name']} – obrázok {i + 1}"
    if VYLEPSENIA["obrazky_bez_duplicit"]:
        seen, uniq = set(), []
        for u, d in imgs:
            if u and u in seen:
                continue
            seen.add(u)
            uniq.append([u, d])
        imgs = uniq
    o["images"] = imgs
    if src["code"] in BIKE_PARAMS:                                                   # 42
        for n, v in BIKE_PARAMS[src["code"]]:
            info_add(o, n, v)
    if src["code"] in BIKE_VEK2:                                                     # 43
        info_append(o, "Vek", BIKE_VEK2[src["code"]])
    for n, vals in MANUAL_INFO.get(src["code"], {}).items():                         # 20 (ručné úpravy)
        for p in o["info"]:
            if p[0] == n:
                p[1] = list(vals)
    if VYLEPSENIA["koleso_nie_bicykel"]:
        for k in ("name", "short", "desc"):
            o[k] = fix_bicykel(o[k])
        o["images"] = [[u, fix_bicykel(d) if d else d] for u, d in o["images"]]
    if VYLEPSENIA["popis_bez_cz_predajcov"]:
        o["desc"] = re.sub(r"<p>(?:(?!</p>).)*(?:ycf-riding\.cz/dealers|motoquadshop\.cz)(?:(?!</p>).)*</p>\s*", "", o["desc"], flags=re.S)
    o["warranty"], o["appendix"] = "", ""
    if re.search(WARRANTY["name_match"], o["name"]) and not re.search(WARRANTY["name_exclude"], o["name"], re.I):
        o["warranty"], o["appendix"] = WARRANTY["warranty"], WARRANTY["appendix"]
    o["logistic"] = None
    if VYLEPSENIA["logistika"]:
        # Atypické sú LEN celé motorky (rovnaké pravidlo ako záruka). Kategória „MOTORKY YCF“ ani príznak dodávateľa
        # sa neberú: označili aj e-odrážadlá a olej, ktoré sa potom nedali doručiť kuriérom (Filip 30. 12. 2026).
        bike = bool(o["warranty"])
        o["logistic"] = {"WEIGHT": src.get("weight", ""), "DEPTH": src.get("depth", ""), "WIDTH": src.get("width", ""),
                         "HEIGHT": src.get("height", ""), "ATYPICAL": "1" if bike else "0"}
    shop = SHOP.get(o["code"])
    if VYLEPSENIA["kategoria_shoptet"] and SHOP:
        rucna = [v for v in (shop or {}).get("kat", []) if v not in FEED_KATEGORIE]
        old_packy = contains(src["default_category"], "Páčky") and "Páčky" not in src["default_category"]
        if (shop is None or not shop.get("kat") or old_packy) and not rucna:
            k = KAT_PODLA_KATEGORIE.get(src["default_category"])
            if k:
                o["info"] = [p for p in o["info"] if p[0] != "Kategória"] + [["Kategória", [k]]]
                o["kat_doplnena"] = k
    if VYLEPSENIA["model_zo_surodencov"] and SHOP and not (shop or {}).get("model"):
        sib = SIBLING_MODEL.get(src["guid"])
        if sib:
            o["info"].append(["Pre YCF model", list(sib)])
            o["model_doplneny"] = True
    clothes = VYLEPSENIA["skryt_oblecenie"] and (
        any(any(k.lower() in c.lower() for k in SKRYT_KATEGORIE) for c in src["categories"] + [src["default_category"]])
        or any(re.search(r"\b" + re.escape(w) + r"\b", src["name"], re.I) for w in SKRYT_NAZOV))
    o["hidden_reason"] = "oblečenie/nemoto" if clothes else ""
    o["hidden"] = bool(clothes or q["yacco"] or q["akce"] or q["vypredane_navzdy"] or qo["belray"]   # 999999
                       or q["bez_ceny"] or q["nechceme"])
    return o


# chybné preklady Googlu (CS -> SK) v názvoch a popisoch YCF – opravujú sa po preklade
GLOSAR = [
    (r"\b(Zadn|Predn)ý kompletný bicykel", lambda m: m.group(1) + "é kompletné koleso"),
    (r"\b(zadn|predn)ého kompletného bicykla", lambda m: m.group(1) + "ého kompletného kolesa"),
    (r"\bBicykel - (predn|zadn)ý", lambda m: "Koleso - " + m.group(1) + "é"),
    (r"(<strong>|<b>)Prenos(</strong>|</b>)", lambda m: m.group(1) + "Prevodovka" + m.group(2)),
]
BICYKEL = [("bicyklami", "kolesami"), ("bicyklom", "kolesom"), ("bicyklov", "kolies"), ("bicykla", "kolesa"),
           ("bicykle", "kolesá"), ("bicykli", "kolese"), ("bicykel", "koleso")]


def fix_bicykel(s):
    for a, b in GLOSAR:
        s = re.sub(a, b, s, flags=re.I)
    for a, b in BICYKEL:
        s = re.sub(a, lambda m, b=b: b.capitalize() if m.group(0)[0].isupper() else b, s, flags=re.I)
    return s


SIBLING_MODEL = {}   # GUID produktu dodávateľa -> Pre YCF model z iného variantu v Shoptete
SHOPTET_FULL = ROOT / os.environ.get("SHOPTET_FULL_FILE", "shoptet-export-full.xml")


def load_shoptet(path: Path) -> dict:
    """Denný Shoptet export (všetky produkty): pre YCF kódy filtre Kategória a Pre YCF model."""
    out = {}
    if not path.exists() or path.stat().st_size < 1000:
        return out
    for _, el in ET.iterparse(path):
        if el.tag != "SHOPITEM":
            continue
        code = el.findtext("CODE") or ""
        if code.startswith("Y_"):
            d = {"kat": [], "model": []}
            for p in el.findall("INFORMATION_PARAMETERS/INFORMATION_PARAMETER"):
                n = p.findtext("NAME")
                vals = [(v.text or "").strip() for v in p.findall("VALUE")]
                if n == "Kategória":
                    d["kat"] += vals
                elif n == "Pre YCF model":
                    d["model"] += vals
            out[code] = d
        el.clear()
    return out


SHOP_MIN = 1500   # menej YCF kódov v exporte = export chýba/je filtrovaný -> kategória a model sa nedopĺňajú


def prepare_shoptet(items: list[dict]):
    global SHOP, KAT_PODLA_KATEGORIE, SIBLING_MODEL
    if not SHOPTET_FULL.exists() or SHOPTET_FULL.stat().st_size < 1000:
        data = pi_asset("shoptet-export.xml.gz", 30)    # celý export fullgas z Pi (1× denne)
        if data:
            SHOPTET_FULL.write_bytes(data)
    SHOP = load_shoptet(SHOPTET_FULL)
    if len(SHOP) < SHOP_MIN:
        print(f"YCF: Shoptet export má len {len(SHOP)} YCF produktov – Kategória/Pre YCF model sa nedopĺňajú")
        SHOP, KAT_PODLA_KATEGORIE, SIBLING_MODEL = {}, {}, {}
        return
    votes, sib = {}, {}
    for s in items:
        d = SHOP.get("Y_" + s["code"])
        if not d:
            continue
        for v in d["kat"]:
            if v not in FEED_KATEGORIE:
                votes.setdefault(s["default_category"], {}).setdefault(v, 0)
                votes[s["default_category"]][v] += 1
        if d["model"] and s["guid"] and s["guid"] not in sib:
            sib[s["guid"]] = d["model"]
    KAT_PODLA_KATEGORIE = {c: max(v, key=v.get) for c, v in votes.items()}
    SIBLING_MODEL = sib


def build(items: list[dict], tr: dict, slovnik: dict) -> list[dict]:
    global TEXTY
    TEXTY = load_json(CACHE_DIR / "ycf-texty.json")
    if not SHOP:
        prepare_shoptet(items)
    first = [transform(s, tr, slovnik) for s in items]
    return [transform(s, tr, slovnik, prev) for s, prev in zip(items, first)]


# ---------------------------------------------------------------- výstup pre Shoptet

def normalize(o: dict) -> dict:
    """Viditeľné polia výstupu (rovnaké ako vo výstupe Mergada) – na zápis aj porovnanie."""
    return {
        "CODE": o["code"], "NAME": o["name"], "SHORT_DESCRIPTION": o["short"], "DESCRIPTION": o["desc"],
        "MANUFACTURER": o["manufacturer"], "SUPPLIER": o.get("supplier", ""),
        "IMAGES": [[u, d] for u, d in o["images"]],
        "TEXT_PROPERTIES": [[n, v] for n, v in o.get("text_props", [])],
        "INFORMATION_PARAMETERS": [[n, list(v)] for n, v in o["info"]],
        "EAN": o["ean"], "STANDARD_PRICE": o["standard_price"], "PRICE_VAT": o["price_vat"],
        "AVAILABILITY_OUT_OF_STOCK": o["avail_oos"], "IMAGE_REF": o["image_ref"],
        "WARRANTY": o.get("warranty", ""), "APPENDIX": o.get("appendix", ""), "LOGISTIC": o.get("logistic"),
        "hidden": o["hidden"],
    }


def to_xml(rows: list[dict]) -> str:
    out = ['<?xml version="1.0" encoding="utf-8"?>', "<SHOP>"]
    for r in rows:
        if r["hidden"]:
            continue
        x = ["<SHOPITEM>", f"<CODE>{escape(r['CODE'])}</CODE>", f"<NAME>{escape(r['NAME'])}</NAME>"]
        if r.get("APPENDIX"):
            x.append(f"<APPENDIX>{escape(r['APPENDIX'])}</APPENDIX>")
        if r["SHORT_DESCRIPTION"]:
            x.append(f"<SHORT_DESCRIPTION><![CDATA[{r['SHORT_DESCRIPTION']}]]></SHORT_DESCRIPTION>")
        if r["DESCRIPTION"]:
            x.append(f"<DESCRIPTION><![CDATA[{r['DESCRIPTION']}]]></DESCRIPTION>")
        for tag in ("MANUFACTURER", "SUPPLIER", "WARRANTY"):
            if r[tag]:
                x.append(f"<{tag}>{escape(r[tag])}</{tag}>")
        imgs = [(u, d) for u, d in r["IMAGES"] if u or not VYLEPSENIA["obrazky_bez_prazdnych"]]
        if imgs:
            x.append("<IMAGES>" + "".join(
                (f"<IMAGE{' description=' + quoteattr(d) if d else ''}>{escape(u)}</IMAGE>" if u
                 else f"<IMAGE{' description=' + quoteattr(d) if d else ''} />") for u, d in imgs) + "</IMAGES>")
        if r["TEXT_PROPERTIES"]:
            x.append("<TEXT_PROPERTIES>" + "".join(
                f"<TEXT_PROPERTY><NAME>{escape(n)}</NAME><VALUE>{escape(v)}</VALUE></TEXT_PROPERTY>"
                for n, v in r["TEXT_PROPERTIES"]) + "</TEXT_PROPERTIES>")
        if r["INFORMATION_PARAMETERS"]:
            x.append("<INFORMATION_PARAMETERS>" + "".join(
                f"<INFORMATION_PARAMETER><NAME>{escape(n)}</NAME>" + "".join(f"<VALUE>{escape(v)}</VALUE>" for v in vals)
                + "</INFORMATION_PARAMETER>" for n, vals in r["INFORMATION_PARAMETERS"]) + "</INFORMATION_PARAMETERS>")
        lg = r.get("LOGISTIC")
        if lg:
            dims = "".join(f"<{t}>{escape(lg[t])}</{t}>" for t in ("WEIGHT", "DEPTH", "WIDTH", "HEIGHT") if num(lg[t]))
            if dims:
                x.append(f"<LOGISTIC>{dims}</LOGISTIC>")
            x.append(f"<ATYPICAL_PRODUCT><ATYPICAL_SHIPPING>{lg['ATYPICAL']}</ATYPICAL_SHIPPING>"
                     f"<ATYPICAL_BILLING>{lg['ATYPICAL']}</ATYPICAL_BILLING></ATYPICAL_PRODUCT>")
        for tag in ("EAN", "STANDARD_PRICE", "PRICE_VAT", "AVAILABILITY_OUT_OF_STOCK", "IMAGE_REF"):
            if r[tag]:
                x.append(f"<{tag}>{escape(r[tag])}</{tag}>")
        x.append("</SHOPITEM>")
        out.append("".join(x))
    out.append("</SHOP>")
    return "\n".join(out) + "\n"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


# ---------------------------------------------------------------- beh na GitHube

MIN_ITEMS = 2000            # menej položiek od dodávateľa / viditeľných = chyba, feed sa nezverejní


def translate_missing(items, tr, sl, raw_pre):
    """Nové texty, ktoré ešte nie sú v cache/slovníku, preloží Google (rovnaký prekladač ako Mergado Translate)."""
    import yaml
    from feeds.translate import Budget, GoogleTranslate
    key = os.environ.get("GOOGLE_TRANSLATE_KEY", "")
    conf = yaml.safe_load((ROOT / "config.yaml").read_text("utf-8"))["translation"]
    budget = Budget(conf["max_chars_per_run"], conf["max_chars_per_month"], CACHE_DIR / "_usage.json")
    gt = GoogleTranslate(key, conf["source_lang"], conf["target_lang"]) if key else None
    stats = {"preložené_teraz": 0, "čaká_na_preklad": 0}
    long_todo = {"text": set(), "html": set()}
    for s in items:
        for k, fmt in (("name", "text"), ("short", "html"), ("desc", "html")):
            t = (s[k] or "").strip()
            if t and h(t) not in tr:
                long_todo[fmt].add(t)
    short_todo = {kind: sorted(v - set(sl.get(kind, {}))) for kind, v in raw_pre.items()}
    for fmt, texts in long_todo.items():
        ok = [t for t in sorted(texts) if gt and budget.take(len(t))]
        stats["čaká_na_preklad"] += len(texts) - len(ok)
        if ok:
            for src, dst in zip(ok, gt.translate(ok, fmt)):
                tr[h(src)] = dst
            stats["preložené_teraz"] += len(ok)
    for kind, texts in short_todo.items():
        ok = [t for t in texts if t and gt and budget.take(len(t))]
        stats["čaká_na_preklad"] += len(texts) - len(ok)
        if ok:
            for src, dst in zip(ok, gt.translate(ok, "text")):
                sl.setdefault(kind, {})[src] = html.unescape(dst)
            stats["preložené_teraz"] += len(ok)
    budget.save()
    return stats


def pre_translation_texts(items, sl):
    """Názvy/hodnoty parametrov tak, ako vstupujú do prekladu (pravidlo 32)."""
    need = {"info_name": set(), "info_value": set(), "param_name": set(), "param_value": set()}

    def spy(kind, value):
        need[kind].add(value)
        return value
    for s in items:
        for n, v in s["params"]:
            need["param_name"].add(n)
            need["param_value"].add(v)
    global _SPY
    _SPY = spy
    try:
        build(items, {}, sl)
    finally:
        _SPY = None
    return need


_SPY = None


def supplier_url():
    url = os.environ.get("YCF_FEED_URL", "").strip()
    if url:
        return url
    from feeds import ycf_mergado      # počas prechodu: URL dodávateľa z Mergado projektu
    return ycf_mergado.load_url()


SUPPLIER_FILE = ROOT / "ycf-supplier.xml"   # GitHub Actions cache medzi behmi
SUPPLIER_DATE = ROOT / "ycf-supplier.date"  # deň (UTC), kedy sa feed stiahol


def pi_asset(name: str, max_age_h: float) -> bytes | None:
    """Súbor z Raspberry Pi v predajni (release "export" v súkromnom ktzeurope/ktz-shoptet-export, 28. 12. 2026).
    Pi sťahuje zdroje, ktoré Shoptet púšťa len z pevnej IP. Vráti rozbalený obsah, ak je čerstvejší ako max_age_h."""
    import datetime as dt
    import gzip
    import requests
    tok = os.environ.get("EXPORT_REPO_TOKEN", "").strip()
    if not tok:
        return None
    api = "https://api.github.com/repos/ktzeurope/ktz-shoptet-export/releases"
    hdr = {"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json"}
    try:
        rel = requests.get(f"{api}/tags/export", headers=hdr, timeout=60)
        rel.raise_for_status()
        a = next((x for x in rel.json().get("assets", []) if x["name"] == name), None)
        if not a:
            print(f"YCF: Pi – {name} chýba")
            return None
        upd = dt.datetime.fromisoformat(a["updated_at"].replace("Z", "+00:00"))
        age = (dt.datetime.now(dt.timezone.utc) - upd).total_seconds() / 3600
        if age > max_age_h:
            print(f"YCF: Pi – {name} je starý ({age:.1f} h)")
            return None
        r = requests.get(f"{api}/assets/{a['id']}", headers={**hdr, "Accept": "application/octet-stream"}, timeout=300)
        r.raise_for_status()
        data = gzip.decompress(r.content) if name.endswith(".gz") else r.content
        if b"<SHOPITEM" not in data[:300000]:
            print(f"YCF: Pi – {name} neobsahuje produkty")
            return None
        print(f"YCF: Pi – {name} ({age:.1f} h starý)")
        return data
    except Exception as e:  # noqa: BLE001 – Pi je primárny zdroj, pri chybe záloha (Worker / cache)
        print(f"YCF: Pi – {name} sa nepodarilo načítať: {type(e).__name__}")
        return None


def load_supplier() -> bytes:
    """Feed dodávateľa sa sťahuje MAX. 1× DENNE (Filip 25. 12. 2026 – Shoptet pri častom sťahovaní vracia 403).
    Ďalšie behy v ten istý deň použijú kópiu z cache. Pri chybe 3 pokusy, potom posledná kópia (max. 48 h)."""
    import datetime as dt
    import time
    import requests
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    pi = pi_asset("dalfos.xml.gz", 8)        # Pi sťahuje DALFOS každé 3 h z pevnej IP – primárny zdroj
    if pi:
        SUPPLIER_FILE.write_bytes(pi)
        SUPPLIER_DATE.write_text(today)
        return pi
    have = SUPPLIER_FILE.exists() and SUPPLIER_DATE.exists()
    if have and SUPPLIER_DATE.read_text().strip() == today:
        print("YCF: feed dodávateľa už dnes stiahnutý – použije sa kópia z", today)
        return SUPPLIER_FILE.read_bytes()
    last_err = None
    for i in range(3):
        try:
            url, params = supplier_url(), None
            if "?token=" in url:    # Cloudflare Worker: token môže obsahovať #, ], = … -> poslať zakódovaný
                url, tok = url.split("?token=", 1)
                params = {"token": tok}
            r = requests.get(url, params=params, timeout=300)
            r.raise_for_status()
            if b"<SHOPITEM" not in r.content[:200000]:
                raise RuntimeError("feed dodávateľa neobsahuje produkty")
            SUPPLIER_FILE.write_bytes(r.content)
            SUPPLIER_DATE.write_text(today)
            return r.content
        except Exception as e:  # noqa: BLE001
            last_err = e
            print(f"YCF: feed dodávateľa sa nepodarilo stiahnuť (pokus {i + 1}): "
                  f"{getattr(getattr(e, 'response', None), 'status_code', '')} {type(e).__name__}")  # bez URL (token)
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status in (403, 429):   # zákaz / denný limit -> neopakovať, ďalšie pokusy by blokovanie len predĺžili
                break
            if i < 2:
                time.sleep(120)
    if have:
        old = dt.date.fromisoformat(SUPPLIER_DATE.read_text().strip())
        if (dt.date.fromisoformat(today) - old).days <= 2:
            print("YCF: použije sa posledná stiahnutá kópia z", old)
            return SUPPLIER_FILE.read_bytes()
    st = getattr(getattr(last_err, "response", None), "status_code", "")
    raise RuntimeError(f"YCF: feed dodávateľa nedostupný (HTTP {st}) a záloha chýba alebo je staršia ako 48 h")


def main() -> int:
    items = parse_supplier(load_supplier())
    if len(items) < MIN_ITEMS:
        raise RuntimeError(f"YCF: od dodávateľa len {len(items)} položiek (min {MIN_ITEMS}) – feed sa nezverejní")
    tr_path, sl_path = CACHE_DIR / "ycf.json", CACHE_DIR / "ycf-slovnik.json"
    tr, sl = load_json(tr_path), load_json(sl_path)
    stats = translate_missing(items, tr, sl, pre_translation_texts(items, sl))
    rows = [normalize(o) for o in build(items, tr, sl)]
    visible = [x for x in rows if not x["hidden"]]
    if len(visible) < MIN_ITEMS:
        raise RuntimeError(f"YCF: len {len(visible)} viditeľných položiek (min {MIN_ITEMS}) – feed sa nezverejní")
    out = ROOT / "public"
    out.mkdir(exist_ok=True)
    (out / "ycf.xml").write_text(to_xml(rows), "utf-8")
    tr_path.write_text(json.dumps(tr, ensure_ascii=False, indent=0, sort_keys=True), "utf-8")
    sl_path.write_text(json.dumps(sl, ensure_ascii=False, indent=1, sort_keys=True), "utf-8")
    rep = {"feed": "ycf", "dodavatel": len(items), "vo_feede": len(visible), "skryte": len(rows) - len(visible),
           "zaruka_3_roky": sum(1 for x in visible if x["WARRANTY"]), "vylepsenia": VYLEPSENIA, **stats}
    (out / "ycf-report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
