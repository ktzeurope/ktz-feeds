"""Google Nákupy feed pre fullgas.shop – náhrada Mergado projektu „Google Nákupy [sk]“ (190125).

Zdroj: verejný Google export Shoptetu (GitHub ho stiahne priamo, Pi netreba).
Pravidlá sú prepísané z Mergada v rovnakom poradí. Statické dáta (stĺpce, ktoré Mergado
bralo z nahraných CSV) sú v data/google-static.json:
  issue_ids  – produkty s textom na obrázku (Google ich zamietol) → skryť
  count      – predané kusy za 12 mesiacov → custom_label_0
  label2     – predajnosť v maloobchode → custom_label_2
Výstup: public/google.xml
"""
import gzip
import json
import math
import os
import re
import sys
import urllib.request
from copy import deepcopy

from lxml import etree

G = "http://base.google.com/ns/1.0"
NS = "{%s}" % G
SRC = "https://www.fullgas.shop/google/export/products.xml"
STATIC = os.path.join(os.path.dirname(__file__), "..", "data", "google-static.json")
OUT = os.path.join("public", "google.xml")
MIN_ITEMS = 5000   # menej = chybný export zo Shoptetu, feed sa neprepíše (Google a Facebook by produkty vymazali)

COLOR_BAD = re.compile(r"^(farby 20|štandardná|Prav|.avé|[Rr]eplika)")
BRAND_FROM_TITLE = [  # (podmienka na názov alebo id, značka) – len ak značka chýba
    (lambda t, i: re.search(r"(?i)acerbis", t), "ACERBIS"),
    (lambda t, i: re.search(r"(?i)moose", t), "MOOSE RACING"),
    (lambda t, i: re.search(r"(?i)motion pro", t), "Motion Pro"),
    (lambda t, i: "TRW" in t, "Lucas TRW"),
    (lambda t, i: re.search(r"(?i)twin ?air", t), "Twin Air"),
    (lambda t, i: re.search(r"(?i)moto-?master", t), "Moto-Master"),
    (lambda t, i: re.search(r"(?i)grosskopf", t), "Grosskopf"),
    (lambda t, i: "CHAMPION" in t, "Champion"),
    (lambda t, i: re.search(r"(?i)polisport", t), "Polisport"),
    (lambda t, i: i == "26012844", "100%"),
    (lambda t, i: i == "JTC420HDRSL", "JT Sprockets"),
    (lambda t, i: "HGS" in t, "HGS"),
]
MANUAL = {  # ručné úpravy produktov z Mergada (pravidlo „produkt“)
    "16783": {"g:identifier_exists": "yes"},
}
IMAGE_OVERRIDE = {  # hlavná fotka bez log (Google starú zamietol) – súbor v Shoptete nemazať
    "Y_26-LITE88-STD": "https://www.fullgas.shop/user/documents/upload/pitbike/lite-88s-farebny-2026-bez-log.jpg",
}
PREPOSITIONS = {"a", "i", "k", "ku", "o", "s", "so", "v", "vo", "z", "zo", "na", "do", "od", "po", "pre", "pri", "za", "bez", "cez", "nad", "pod", "pred", "a", "aj", "alebo", "–", "-", "/", "+", ","}


def price_num(s):
    m = re.match(r"\s*([0-9]+(?:[.,][0-9]+)?)", s or "")
    return float(m.group(1).replace(",", ".")) if m else math.nan


class P:
    """Jeden produkt: jednoduché polia ako text, opakované elementy nechané ako XML."""

    SIMPLE = None

    def __init__(self, it):
        self.el = it

    def get(self, name):
        e = self.el.find(self._tag(name))
        return (e.text or "").strip() if e is not None else ""

    def set(self, name, value, after=None):
        tag = self._tag(name)
        e = self.el.find(tag)
        if value == "":
            if e is not None:
                self.el.remove(e)
            return
        if e is None:
            e = etree.SubElement(self.el, tag)
        e.text = value

    @staticmethod
    def _tag(name):
        return NS + name[2:] if name.startswith("g:") else name


def truncate(title, n=150):
    if len(title) <= n:
        return title
    cut = title[: n + 1]
    cut = cut[: cut.rfind(" ")] if " " in cut else title[:n]
    words = cut.split(" ")
    while len(words) > 1 and words[-1].lower() in PREPOSITIONS:
        words.pop()
    return " ".join(words).rstrip(" ,–-/")


def transform(it, st):
    p = P(it)
    gid = p.get("g:id")
    brand, title = p.get("g:brand"), p.get("title")
    brand_in = brand  # Mergado vyhodnocuje dotaz štítku značky na pôvodnej značke
    # normalizácia (Mergado orezáva biele znaky)
    for ch in it:
        if len(ch) == 0 and ch.text is not None:
            ch.text = ch.text.strip()
    # 1  g:description z description
    desc = it.findtext("description") or ""
    p.set("g:description", desc)
    d = it.find("description")
    if d is not None:
        it.remove(d)
    # 1.5 / 1.75  g:mpn z kódu (YCF, Stomp) bez predpony
    if (gid.startswith("Y_") and brand == "YCF") or (gid.startswith("T_") and brand == "STOMP"):
        p.set("g:mpn", re.sub(r"^[YT]_", "", gid))
    # 1.76–1.79  farba a veľkosť z názvu, ak chýbajú
    if (p.get("g:color") == "" and re.search(r"Farba: .", title)
            and not re.search(r"Farba: (farby 20|štandardná|Prav|.avé|[Rr]eplika)", title)):
        p.set("g:color", re.sub(r"^.*Farba: *(.+)$", r"\1", title))
    # 1.775  g:color, ktoré nie je farba
    if COLOR_BAD.search(p.get("g:color")):
        p.set("g:color", "")
    if p.get("g:size") == "" and re.search(r"Veľkosť: .", title):
        p.set("g:size", re.sub(r"^.*Veľkosť: *(.+)$", r"\1", title))
    # 1.8 / 1.81  Acerbis bez EAN – g:mpn z kódu
    acerbis_code = (p.get("g:mpn") == "" and p.get("g:gtin") == ""
                    and re.match(r"^[0-9]{7}[.][0-9]{3}", gid))
    acerbis_title = re.search(r"(?i)acerbis", title)
    if acerbis_code and brand == "" and acerbis_title:
        p.set("g:identifier_exists", "")
    if acerbis_code and (brand == "ACERBIS" or (brand == "" and acerbis_title)):
        p.set("g:mpn", gid)
    # 1.82  chýbajúca značka z názvu
    if brand == "":
        for cond, val in BRAND_FROM_TITLE:
            if cond(title, gid):
                p.set("g:brand", val)
    brand = p.get("g:brand")
    # 2  oprava g:id (bodky → podčiarkovníky)
    gid = gid.replace(".", "_")
    p.set("g:id", gid)
    # 3.5  hlavná fotka
    if gid in IMAGE_OVERRIDE:
        p.set("g:image_link", IMAGE_OVERRIDE[gid])
    # 4  g:product_type
    pt = re.sub(r" / ", " ", re.sub(r" - ", " ", p.get("g:product_type")))
    p.set("g:product_type", pt)
    # 6  chýbajúci popis
    if p.get("g:description") == "" and desc.strip() == "":
        p.set("g:description", f"{p.get('title')} {gid} {pt}")
    # 8  Google kategória bez HTML
    gpc = p.get("g:google_product_category")
    if gpc:
        p.set("g:google_product_category", re.sub(r"<[^>]*>", "", gpc))
    # 9  skrátiť názov na 150 znakov
    p.set("title", truncate(p.get("title")))
    # 10 dostupnosť
    av = p.get("g:availability").replace("in stock", "in_stock").replace("out of stock", "out_of_stock")
    p.set("g:availability", av)
    # 11 / 14  doprava: Zásielkovňa (zadarmo od 100 €) a DPD
    price = price_num(p.get("g:price"))
    for service, val in (("Zásielkovňa", "3.90 EUR" if price < 100 else "0 EUR"), ("DPD", "4.9 EUR")):
        sh = etree.SubElement(it, NS + "shipping")
        for k, v in (("country", "SK"), ("service", service), ("price", val)):
            etree.SubElement(sh, NS + k).text = v
    # 12  ručné úpravy
    for k, v in MANUAL.get(gid, {}).items():
        p.set(k, v)
    # 16 / 17  predajnosť za 12 mesiacov → custom_label_0
    cnt = st["count"].get(gid)
    if cnt is not None:
        p.set("g:custom_label_0", "Predane_1ks" if cnt == 1 else "Predane_2ks" if cnt == 2 else "Predane_3+")
    # 18  štítok značka
    motorky = "Dirtbike motorky" in pt and "odrážadlo" not in p.get("title")
    m_ = gid.startswith("M_")
    if motorky:
        lab = "motorky"
    elif brand_in == "ACERBIS" and not m_:
        lab = "acerbis"
    elif (gid.startswith("Y_") or brand_in == "YCF") and not m_ and not gid.startswith("T_"):
        lab = "ycf"
    elif gid.startswith("T_") or brand_in == "STOMP":
        lab = "stomp"
    elif m_:
        lab = "mtz"
    else:
        lab = "ostatne"
    p.set("g:custom_label_1", lab)
    # 19 / 20  predajnosť maloobchod
    p.set("g:custom_label_2", st["label2"].get(gid, "bez_predaja"))
    # 21  neplatný EAN
    gt = p.get("g:gtin")
    if gt and not re.match(r"^([0-9]{8}|[0-9]{12,14})$", gt):
        p.set("g:gtin", "")
    # 25  &nbsp; v popise
    if "&nbsp;" in desc.lower():
        p.set("g:description", re.sub(r"(?i)&nbsp;", " ", p.get("g:description")))
    # skrývanie
    if av in ("out of stock", "out_of_stock"):
        return gid, "vypredané"
    if gid in st["issue_ids"]:
        return gid, "text na obrázku"
    if gid.startswith("T_") and price < 5:
        return gid, "lacné tomanon"
    if p.get("g:image_link") == "":
        return gid, "bez obrázka"
    if gid.startswith("M_") and price < 20:
        return gid, "lacné mtz"
    return gid, None


def load_source(path=None):
    if path:
        return etree.parse(path)
    req = urllib.request.Request(SRC, headers={"User-Agent": "ktz-feeds"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return etree.parse(r)


def build(src=None, static=STATIC, out=OUT, min_items=MIN_ITEMS):
    st = json.load(open(static, encoding="utf-8"))
    st["issue_ids"] = set(st["issue_ids"])
    tree = load_source(src)
    ch = tree.find("channel")
    stats, kept = {}, 0
    for it in list(ch.iter("item")):
        gid, hide = transform(it, st)
        if hide:
            stats[hide] = stats.get(hide, 0) + 1
            ch.remove(it)
        else:
            kept += 1
    if kept < min_items:
        raise SystemExit(f"Google feed: len {kept} produktov (min {min_items}) – nezverejní sa")
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    tree.write(out, encoding="utf-8", xml_declaration=True)
    print(f"Google feed: {kept} produktov, skryté: {stats}")
    return kept, stats


if __name__ == "__main__":
    build(*(sys.argv[1:2] or [None]))
