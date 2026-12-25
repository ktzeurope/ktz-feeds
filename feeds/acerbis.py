"""Acerbis Marketing Tool -> Shoptet XML (automatický import).

Pre každú kategóriu z config.yaml (sekcia `acerbis`):
  1. stiahne JSON z marketing.acerbis.it (token sa berie zo stránky kategórie, je viazaný na reláciu),
  2. preloží odseky popisov EN -> SK (Google, rovnaká cache a limity ako feeds.translate; cache/acerbis.json),
  3. overí, že názov kategórie vo feede sedí s názvom v Shoptete (inak by import založil duplicitnú
     kategóriu) – nesedí => kategória sa nepošle, beh skončí chybou a GitHub pošle mail,
  4. podľa exportu zo Shoptetu (secret SHOPTET_EXPORT_URL) zistí, ktoré produkty už existujú:
       - farby už sú varianty jedného produktu  -> pošle sa s jeho GUID (aktualizácia),
       - kód nie je nikde                        -> nový produkt, ALE len keď má cenu na www.acerbis.com
                                                    (predajná aj štandardná cena = cena Acerbis, zverejnený),
       - kód je ešte samostatný produkt (nemigrovaný) -> PRESKOČÍ sa (inak CODE_CONFLICT), je v reporte,
  5. štandardnú cenu (odporúčaná cena Acerbis z www.acerbis.com) doplní LEN variantom, ktoré ju v Shoptete
     nemajú; web sa sťahuje max. raz za `std_price.refresh_days` (1 stránka zoznamu na kategóriu, cache/acerbis_prices.json),
  6. novinky (nové varianty s cenou) sleduje v cache/acerbis_state.json, kým ich acerbis4you.com prvýkrát nemá skladom:
     skladom u dodávateľa -> „Dostupnosť 5-7 dní“, inak „Na dotaz“ (dostupnosť pri vypredaní, len pri sledovaných kódoch),
  7. všetky kategórie zapíše do jedného public/acerbis.xml pre automatický import Shoptetu.

Pri existujúcich produktoch sa predajná cena, sklad, viditeľnosť ani dostupnosť neposielajú (prázdna PRICE_VAT = cena sa
nemení); dostupnosť len pri kódoch v state["availability"] (novinky + schválené zmeny zo štvrťročnej kontroly).

Spustenie:  SHOPTET_EXPORT_URL=... GOOGLE_TRANSLATE_KEY=... python -m feeds.acerbis
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from collections import Counter, OrderedDict
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

import requests
import yaml
from bs4 import BeautifulSoup

from feeds.translate import Budget, GoogleTranslate, h

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"
OUT_DIR = ROOT / "public"
BASE = "https://marketing.acerbis.it"
WEB = "https://www.acerbis.com"     # verejný e-shop Acerbis – zdroj štandardnej (odporúčanej) ceny
A4Y = "https://acerbis4you.com"     # B2B e-shop dodávateľa (Prodeals) – verejný katalóg = len tovar skladom
PAGES = "https://ktzeurope.github.io/ktz-feeds"
FEED_FILE = "acerbis.xml"          # jeden spoločný feed pre všetky kategórie Acerbis

COLOR_SK = {
    "black": "čierna", "black 2": "čierna 2", "red": "červená", "orange 016": "oranžová KTM",
    "black/white": "čierna/biela", "blue": "modrá", "white": "biela", "orange 2": "oranžová 2",
    "silver": "strieborná", "orange": "oranžová", "white/black": "biela/čierna",
    "black/oran.": "čierna/oranžová", "green": "zelená", "white/blue": "biela/modrá",
    "orange/black": "oranžová/čierna", "orange/white": "oranžová/biela", "black/green": "čierna/zelená",
    "black/yell.": "čierna/žltá", "blue/white": "modrá/biela", "yellow": "žltá",
    "yellow 2": "žltá 2",
    # nádrže (kód farby s príponou .700 = verzia nádrže, napr. 090.700)
    "black 700": "čierna", "natural 700": "priesvitná", "clear": "priesvitná", "blue 700": "modrá",
    "red 700": "červená", "grey 700": "sivá", "white 700": "biela", "orange 700": "oranžová",
    "yellow 700": "žltá", "blue 098": "modrá 2",
    # bez farby (montážne sady, jednofarebné diely) – 21. 12. 2026
    "master configuratore": "štandardná", "indefinito": "štandardná", "": "štandardná",
}
BRAND_NICE = {"GAS GAS": "Gas Gas", "HUSQVARNA": "Husqvarna", "KAWASAKI": "Kawasaki", "YAMAHA": "Yamaha",
              "HONDA": "Honda", "SUZUKI": "Suzuki", "BETA": "Beta", "FANTIC": "Fantic", "SHERCO": "Sherco",
              "TRIUMPH": "Triumph", "ROYAL ENFIELD": "Royal Enfield", "CFMOTO": "CFMoto", "BIMOTA": "Bimota",
              "KTM": "KTM", "TM": "TM"}
BRAND_PRIO = ["KTM", "HUSQVARNA", "GAS GAS", "HONDA", "YAMAHA", "KAWASAKI", "SUZUKI", "BETA", "FANTIC", "SHERCO"]
WARN_START = ("Kryt pod motor Acerbis nemusí", "Súčasná montáž", "Nie je kompatibilný")


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub("<[^>]+>", "", t or "").replace("&nbsp;", " ")).strip().lstrip("\ufeff")


def paragraphs_en(desc: str) -> list[str]:
    return [t for t in (norm(x) for x in re.split(r"</?(?:li|p|br|ul)[^>]*>", desc or "")) if t]


def yr(years) -> str:
    ys = sorted(int(y) for y in years)
    return f"{ys[0]}" if ys[0] == ys[-1] else f"{ys[0]}–{ys[-1]}"


def capacity(en_name: str) -> str:
    """'FUEL TANK FOR KTM 12,5L' -> '12,5 l' (objem nádrže do názvu produktu)."""
    ms = re.findall(r"(\d+(?:[.,]\d+)?)\s*LT?(?![A-Z0-9-])", en_name or "")   # posledný údaj (CRF 250 L-M 12,5L)
    return f"{ms[-1].replace('.', ',')} l" if ms else ""


COLOR_WORDS = {   # preklad po slovách pre farby, ktoré nie sú v COLOR_SK (21. 12. 2026 – plasty, chrániče rúk, vodítka…)
    "black": "čierna", "nero": "čierna", "white": "biela", "red": "červená", "rosso": "červená", "blue": "modrá",
    "orange": "oranžová", "arancio": "oranžová", "yellow": "žltá", "yell": "žltá", "yell.": "žltá", "giallo": "žltá",
    "green": "zelená", "verde": "zelená", "grey": "sivá", "silver": "strieborná", "silber": "strieborná",
    "gold": "zlatá", "purple": "fialová", "pink": "ružová", "bordeaux": "bordová", "sand": "piesková",
    "oran.": "oranžová", "clear": "priesvitná", "natural": "priesvitná", "fluo": "fluo", "flou": "fluo",
    "metallic": "metalická", "matt": "matná", "light": "svetlo", "standard": "štandardná", "chameleon": "chameleón",
}


def color_sk(c: dict) -> str:
    en = c["ColorDescription_EN"].split(" - ", 1)[-1].strip().lower()
    if en in COLOR_SK:
        return COLOR_SK[en]
    m = re.fullmatch(r"model year 0*(\d{1,2})", en)          # full kity: farby podľa ročníka (553.024 = 2024)
    if m:
        return f"farby {2000 + int(m.group(1))}"
    m = re.fullmatch(r"replica 0*(\d+)", en)                 # replika starších farieb (553.098 = 1998)
    if m:
        n = int(m.group(1))
        return f"replika {1900 + n}" if 90 <= n <= 99 else f"replika {n}"
    parts = []
    for part in re.split(r"\s*/+\s*", en):
        words = [COLOR_WORDS.get(w, w) for w in part.split()]
        parts.append(" ".join(words))
    return "/".join(p for p in parts if p)


def black_rank(code: str, name: str) -> int:
    """Čierna vždy vpredu: 090 (čierna) -> farby začínajúce čiernou -> ostatné s čiernou -> zvyšok.
    Rovnaké poradie má parameter Farba v Shoptete (určuje poradie dlaždíc); tu určuje poradie fotiek."""
    n = name.lower()
    return 0 if code == "090" or n == "čierna" else 1 if n.startswith("čiern") else 2 if "čiern" in n else 3


# ---------------------------------------------------------------- vstupy
def fetch_acerbis(category: int, page: str, token: str = "", subcats: list[str] | None = None) -> dict[str, dict]:
    """Token v odkazoch Export je viazaný na reláciu (cookie) -> najprv otvoriť stránku kategórie,
    z nej vziať aktuálny token a JSON stiahnuť v tej istej relácii. ACERBIS_TOKEN je len záloha.
    subcats: len tieto podkategórie Acerbis (Description_EN) – napr. pri Tanks len nádrže podľa značiek,
    bez viečiek, kohútov a montážnych sád (tie patria do iných kategórií Shoptetu)."""
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0 (ktz-feeds)"
    html = s.get(f"{BASE}/motorsport/{page}", timeout=120)
    html.raise_for_status()
    m = re.search(r"format=CSV(?:&amp;|&)token=([0-9a-f]{20,})", html.text)
    tok = m.group(1) if m else token
    if not tok:
        raise RuntimeError(f"Acerbis: na stránke /motorsport/{page} sa nenašiel token exportu")
    r = s.get(f"{BASE}/json/v22/motorsport/{category}/products", params={"format": "JSON", "token": tok}, timeout=180)
    r.raise_for_status()
    j = r.json()
    if "Categories" not in j:
        raise RuntimeError(f"Acerbis odmietol export: {str(j)[:200]}")
    prods: dict[str, dict] = {}
    for c in j["Categories"]:
        for sc in c.get("SubCategories", []):
            if subcats and (sc.get("Description_EN") or "").strip().lower() not in {x.lower() for x in subcats}:
                continue
            for p in sc.get("Products", []):
                prods.setdefault(p["Code"], p)       # ten istý kód býva vo viacerých podkategóriách
    return prods


def shop_index(xml_bytes: bytes) -> dict[str, tuple[str, bool]]:
    """kód -> (GUID produktu, je_variant). Zo Shoptet exportu productsComplete."""
    idx: dict[str, tuple[str, bool]] = {}
    for it in ET.fromstring(xml_bytes).iter("SHOPITEM"):
        guid = (it.findtext("GUID") or "").strip()
        code = (it.findtext("CODE") or "").strip()
        if code:
            idx[code] = (guid, False)
        for v in it.iter("VARIANT"):
            vc = (v.findtext("CODE") or "").strip()
            if vc:
                idx[vc] = (guid, True)
    return idx


def shop_category_paths(xml_bytes: bytes) -> dict[str, set[str]]:
    """ID kategórie -> celé cesty názvov, ako ich Shoptet práve má (z DEFAULT_CATEGORY v exporte)."""
    out: dict[str, set[str]] = {}
    for el in ET.fromstring(xml_bytes).iter("DEFAULT_CATEGORY"):
        cid = (el.get("id") or "").strip()
        if cid and (el.text or "").strip():
            out.setdefault(cid, set()).add(cat_path(el.text))
    return out


def cat_path(t: str) -> str:
    """'A >> B > C' -> 'A > B > C' (bez ohľadu na medzery a >>)."""
    return " > ".join(x.strip() for x in re.split(r">+", t or "") if x.strip())


class CategoryMismatch(RuntimeError):
    pass


def safe_err(e: Exception) -> str:
    """Text chyby bez URL – report je verejný a URL obsahuje tajný hash exportu / token Acerbisu."""
    return re.sub(r"https?://\S+", "<url>", str(e))


def check_category(name: str, cat: dict, cats: dict[str, set[str]]) -> None:
    """Shoptet páruje kategóriu podľa NÁZVU. Keď názov vo feede nesedí so Shoptetom, import by založil
    duplicitnú kategóriu (19. 12. 2026) -> taká kategória sa do feedu nepošle a beh skončí chybou (mail)."""
    cid = str(cat["shoptet_category_id"])
    want = cat_path(cat["default_category"])
    if cat_path(cat["category_text"]) != want:
        raise CategoryMismatch(f"{name}: category_text a default_category v config.yaml nemajú rovnakú cestu")
    have = cats.get(cid)
    if not have:
        if cat.get("skip_category_check"):
            return
        raise CategoryMismatch(f"{name}: v exporte Shoptetu nie je produkt s predvolenou kategóriou {cid}, názov sa nedá overiť "
                               "(nová kategória? -> jednorazovo skip_category_check: true)")
    if want not in have:
        raise CategoryMismatch(f"{name}: kategória {cid} sa v Shoptete volá '{' | '.join(sorted(have))}', "
                               f"feed posiela '{want}' -> uprav category_text a default_category v config.yaml")


def shop_std_prices(xml_bytes: bytes) -> dict[str, float]:
    """kód varianty -> štandardná cena v Shoptete (0 = nemá)."""
    out: dict[str, float] = {}
    for v in ET.fromstring(xml_bytes).iter("VARIANT"):
        vc = (v.findtext("CODE") or "").strip()
        if vc:
            try:
                out[vc] = float((v.findtext("STANDARD_PRICE") or "0").replace(",", "."))
            except ValueError:
                out[vc] = 0.0
    return out


def shop_info(xml_bytes: bytes) -> dict[str, tuple[str, float]]:
    """kód varianty -> (názov produktu v Shoptete, aktuálna predajná cena s DPH; 0 = neznáma)."""
    out: dict[str, tuple[str, float]] = {}
    for it in ET.fromstring(xml_bytes).iter("SHOPITEM"):
        name = (it.findtext("NAME") or "").strip()
        for v in it.iter("VARIANT"):
            vc = (v.findtext("CODE") or "").strip()
            if not vc:
                continue
            try:
                pv = float((v.findtext("PRICE_VAT") or "0").replace(",", "."))
            except ValueError:
                pv = 0.0
            out[vc] = (name, pv)
    return out


SHOP_INFO: dict[str, tuple[str, float]] = {}      # naplní fetch_shop (názvy a ceny pre report a porovnanie cien)


def fetch_shop(url: str, manufacturer_id: int) -> tuple[dict[str, tuple[str, bool]], dict[str, set[str]], dict[str, float]]:
    sep = "&" if "?" in url else "?"
    r = requests.get(f"{url}{sep}manufacturerId={manufacturer_id}", timeout=300)
    r.raise_for_status()
    SHOP_INFO.clear()
    SHOP_INFO.update(shop_info(r.content))
    return shop_index(r.content), shop_category_paths(r.content), shop_std_prices(r.content)


def parse_web_prices(html: str) -> dict[str, str]:
    """Zoznam produktov z www.acerbis.com -> {'0027664.090': '149.95', '0027664': '149.95', ...}.
    Cena je pri každej farbe (atribút product-price), plná cena bez zľavy."""
    out: dict[str, str] = {}
    for card in BeautifulSoup(html, "lxml").select("div.card-product"):
        a = card.select_one("a.js-card-product[href]")
        m = re.search(r"/(\d{7})$", a["href"]) if a else None
        if not m:
            continue
        code = m.group(1)
        for b in card.select("button.button-thumb-color"):
            cm = re.search(r"color-([^/]+?)\.svg", b.get("content-image", ""))   # aj 090.700 (nádrže)
            try:
                price = f"{float(b.get('product-price') or 0):.2f}"
            except ValueError:
                continue
            if float(price) <= 0:
                continue
            if cm:
                out[f"{code}.{cm.group(1)}"] = price
            out.setdefault(code, price)
    return out


def fetch_web_prices(path: str) -> dict[str, str]:
    r = requests.get(f"{WEB}/{path.strip('/')}", timeout=120,
                     headers={"User-Agent": "Mozilla/5.0 (ktz-feeds; fullgas.shop - Acerbis dealer)"})
    r.raise_for_status()
    prices = parse_web_prices(r.text)
    if not prices:
        raise RuntimeError("na stránke sa nenašli žiadne ceny (zmenil sa web Acerbis?)")
    return prices


def web_prices(name: str, cat: dict, store: dict, refresh_days: int, today: str) -> str | None:
    """Obnoví ceny kategórie z webu, ak sú staršie ako refresh_days. Vráti text chyby alebo None."""
    paths = cat.get("web_listing")
    if not paths:
        return None
    paths = [paths] if isinstance(paths, str) else list(paths)
    last = store.setdefault("_checked", {}).get(name)
    if last and (date.fromisoformat(today) - date.fromisoformat(last)).days < refresh_days:
        return None
    try:
        for path in paths:
            store.setdefault("prices", {}).update(fetch_web_prices(path))
        store["_checked"][name] = today
        return None
    except Exception as e:                      # web nedostupný -> použije sa posledná cache, skúsi sa zajtra
        return safe_err(e)


# ---------------------------------------------------------------- acerbis4you (sklad dodávateľa)
def a4y_sku(vcode: str) -> str:
    return f"AC {vcode}"


def a4y_in_stock(vcodes: list[str], batch: int = 50, pause: float = 2.0, session=None) -> set[str]:
    """Kódy variantov ('0024253.313'), ktoré acerbis4you.com práve ponúka (bez cien)."""
    return set(a4y_stock(vcodes, batch, pause, session))


def a4y_stock(vcodes: list[str], batch: int = 50, pause: float = 2.0, session=None) -> dict[str, str]:
    """Kódy variantov ('0024253.313'), ktoré acerbis4you.com práve ponúka -> ich cena (s DPH, '89.95'; '' = bez ceny).
    Verejný katalóg (GraphQL, bez prihlásenia) ukazuje len tovar skladom – vypredaný kus z katalógu zmizne
    (overené 20. 12. 2026 na skid plates: všetky zobrazené kusy „In stock“). Jedna požiadavka na 50 kódov.
    Cena sa použije len pri produktoch, ktoré www.acerbis.com vôbec nepredáva (rozhodnutie 22. 12. 2026)."""
    import time
    s = session or requests.Session()
    s.headers.setdefault("User-Agent", "Mozilla/5.0 (ktz-feeds; fullgas.shop - Acerbis dealer)")
    found: dict[str, str] = {}
    todo = sorted(set(vcodes))
    for i in range(0, len(todo), batch):
        part = todo[i:i + batch]
        skus = ",".join(json.dumps(a4y_sku(v)) for v in part)
        q = ("{products(filter:{sku:{in:[%s]}},pageSize:%d){items{sku price_range{minimum_price"
             "{regular_price{value}}}}}}" % (skus, len(part) + 10))
        r = s.post(f"{A4Y}/graphql", json={"query": q}, timeout=60)
        r.raise_for_status()
        j = r.json()
        if j.get("errors") or "data" not in j:
            raise RuntimeError(f"acerbis4you: {str(j.get('errors'))[:200]}")
        for it in j["data"]["products"]["items"] or []:
            sku = (it.get("sku") or "").strip()
            if sku.startswith("AC "):
                try:
                    val = float(it["price_range"]["minimum_price"]["regular_price"]["value"])
                    found[sku[3:]] = f"{val:.2f}" if val > 0 else ""
                except (KeyError, TypeError, ValueError):
                    found[sku[3:]] = ""
        if i + batch < len(todo):
            time.sleep(pause)
    return found


def update_watch(state: dict, stock: set[str] | None, acfg: dict, today: str) -> dict:
    """Sledované novinky: skladom u dodávateľa -> 5-7 dní a prestanú sa sledovať; inak Na dotaz.
    stock=None (acerbis4you nedostupný) -> dostupnosti sa nemenia."""
    watch, avail = state.setdefault("watch", {}), state.setdefault("availability", {})
    res = {"now_in_stock": [], "still_on_request": []}
    if stock is None:
        return res
    for v in sorted(watch):
        if v in stock:
            avail[v] = acfg["availability_supplier_stock"]
            del watch[v]
            res["now_in_stock"].append(v)
            log(state, today, "naskladnené u dodávateľa", v)
        else:
            avail[v] = acfg["availability_on_request"]
            res["still_on_request"].append(v)
    return res


def log(state: dict, today: str, event: str, code: str) -> None:
    lg = state.setdefault("log", [])
    lg.append({"date": today, "event": event, "code": code})
    del lg[:-500]


# ---------------------------------------------------------------- jeden produkt
def product_noun(p: dict, cat: dict) -> tuple[str, str]:
    """Podstatné meno do názvu a krátky úvod. `noun_rules` v config.yaml: [[regex na EN názov, noun, short_intro?], ...]
    – prvé zhodné pravidlo vyhrá (kategória s rôznymi typmi produktov, napr. chrániče rúk vs. montážne sady)."""
    en = p.get("ProductName_EN") or ""
    for rule in cat.get("noun_rules") or []:
        if re.search(rule[0], en, re.I):
            return rule[1], (rule[2] if len(rule) > 2 else cat["short_intro"])
    return cat["product_noun"], cat["short_intro"]


def acerbis_sources(cat: dict) -> list[dict]:
    """Zdroje kategórie: `sources` (viac stránok Marketing Tool do jednej kategórie Shoptetu, napr. full kity
    všetkých značiek) alebo pôvodné acerbis_category / acerbis_page / acerbis_subcategories."""
    if cat.get("sources"):
        return [{"category": x["category"], "page": x.get("page", x["category"]), "subcategories": x.get("subcategories"),
                 "params": x.get("params")} for x in cat["sources"]]
    return [{"category": cat["acerbis_category"], "page": cat.get("acerbis_page", cat["acerbis_category"]),
             "subcategories": cat.get("acerbis_subcategories")}]


def fetch_sources(cat: dict, token: str = "", fetch=None) -> dict[str, dict]:
    fetch = fetch or fetch_acerbis
    prods: dict[str, dict] = {}
    for src in acerbis_sources(cat):
        for code, p in fetch(src["category"], src["page"], token, src["subcategories"]).items():
            if code not in prods and src.get("params"):
                # parametre podľa zdroja (napr. Typ blastrov podľa sekcie Acerbis) – prvý zdroj vyhrá (22. 12. 2026)
                p = {**p, "_params": dict(src["params"])}
            prods.setdefault(code, p)
    exclude = cat.get("exclude_name")
    if exclude:
        prods = {c: p for c, p in prods.items() if not re.search(exclude, p.get("ProductName_EN") or "", re.I)}
    return prods


UNIVERSAL_BRANDS = 3                # viac značiek ako toto -> názov „… – univerzálne“
GENERIC_EN = {"HANDGUARDS", "HANDGUARD", "HAND", "GUARDS", "GUARD", "KIT", "COMPLETE", "SPARE", "PARTS", "ACERBIS",
              "MOUNTING", "MONT", "DISC", "COVER", "FORK", "GAITERS", "GAITER", "SHOE", "SWINGARM", "PROTECTION",
              "PROTECTIONS", "PROTECTOR", "PROTECTORS", "CHAIN", "GUIDE", "SLIDER", "REPLACEMENT", "INSERTS",
              "BRAKE", "LEVER", "LEVERS"}   # typ výrobku je už v slovenskom podstatnom mene


def model_name(en: str) -> str:
    """'MX UNIKO VENTED HANDGUARDS FOR KTM' -> 'MX Uniko Vented' (model z anglického názvu bez typu výrobku)."""
    head = re.split(r"\s+FOR\s+", en or "", maxsplit=1, flags=re.I)[0]
    words = [w for w in re.split(r"\s+", head.strip()) if w and w.upper() not in GENERIC_EN]
    return " ".join(w if (len(w) <= 3 or any(ch.isdigit() for ch in w)) else w.title() for w in words)


COMPAT_MAX_BYTES = 24000            # dlhšia tabuľka kompatibility -> skrátený zápis (jeden riadok na značku)


def compat_table(apps: list[tuple]) -> str:
    """Tabuľka Značka | Model | Roky. Pri stovkách modelov (univerzálne chrániče rúk) by popis prekročil 32 767 bajtov
    a Shoptet by nespravil XLSX export produktov -> jeden riadok na značku, modely s rokmi za sebou (26. 12. 2026)."""
    head = "<h2>Kompatibilita</h2><table><thead><tr><th>Značka</th>"
    rows = "".join(f"<tr><td>{escape(BRAND_NICE.get(b, b))}</td><td>{escape(m)}</td><td>{yr(y)}</td></tr>" for b, m, y in apps)
    full = f"{head}<th>Model</th><th>Roky</th></tr></thead><tbody>{rows}</tbody></table>"
    if len(full.encode("utf-8")) <= COMPAT_MAX_BYTES:
        return full
    by_brand: dict[str, list[str]] = OrderedDict()
    for b, m, y in apps:
        by_brand.setdefault(BRAND_NICE.get(b, b), []).append(f"{escape(m)} ({yr(y)})")
    rows = "".join(f"<tr><td>{escape(b)}</td><td>{', '.join(ms)}</td></tr>" for b, ms in by_brand.items())
    return f"{head}<th>Modely (roky)</th></tr></thead><tbody>{rows}</tbody></table>"


def build_item(code: str, p: dict, tr: dict[str, str], cat: dict) -> dict:
    apps = [(a["Brand"].strip(), m["Name"].strip(), m["Years"]) for a in p.get("Applications", []) for m in a["Models"]]
    brands = sorted({b for b, _, _ in apps}, key=lambda b: BRAND_PRIO.index(b) if b in BRAND_PRIO else 99)
    noun, intro = product_noun(p, cat)
    if len(brands) > UNIVERSAL_BRANDS:
        # pasuje na veľa značiek (napr. chrániče rúk na 20 značiek) -> krátky názov, kompatibilita je v popise
        # a parametroch (rozhodnutie 21. 12. 2026)
        model = model_name(p.get("ProductName_EN", ""))
        name = f"{noun} Acerbis {model} – univerzálne" if model else f"{noun} Acerbis – univerzálne"
    elif apps:
        main = brands[0]
        shown = list(dict.fromkeys(m for b, m, _ in apps if b == main))
        txt = " / ".join(shown[:3]) + (" …" if len(shown) > 3 else "")
        name = f"{noun} Acerbis {BRAND_NICE.get(main, main.title())} {txt} {yr([y for *_, ys in apps for y in ys])}"
        others = [BRAND_NICE.get(b, b.title()) for b in brands[1:]]
        cap = capacity(p.get("ProductName_EN", "")) if cat.get("name_capacity") else ""
        if cap:
            name += f" – {cap}"
        if others:
            name += " (aj " + ", ".join(others) + ")"
    else:
        name = f"{noun} Acerbis – {p['ProductName_EN'].title()} ({code})"

    ps = [tr[h(x)] for x in paragraphs_en(p.get("Description_EN"))]
    body = [x for x in ps if not x.endswith(":")]
    warn = [x for x in body if x.startswith(WARN_START)]
    feat = [x for x in body if x not in warn]
    html = []
    if feat:
        html.append(f"<h2>{noun} Acerbis – vlastnosti</h2><ul>" + "".join(f"<li>{escape(x)}</li>" for x in feat) + "</ul>")
    if apps:
        html.append(compat_table(apps))
    if warn:
        html.append("<h3>Upozornenie</h3><p>" + " ".join(escape(x) for x in warn) + "</p>")
    att = [a for a in p.get("Attachments", []) if a.get("IsMountingInstruction")]
    if att:
        html.append(f'<p><a href="{BASE + urllib.parse.quote(att[0]["Url"])}" target="_blank" rel="noopener">Návod na montáž (PDF)</a></p>')
    mat = norm(p.get("Materials_EN") or "").replace("•", " ").replace("Plastic", "plast").replace("Steel", "oceľ").replace("Aluminium", "hliník").strip()
    if mat:
        html.append(f"<p>Materiál: {escape(mat)}</p>")
    html.append(f"<p>Kód výrobcu: {code}</p>")
    fit = ", ".join(f"{BRAND_NICE.get(b, b)} {m} ({yr(y)})" for b, m, y in apps[:6]) + (" a ďalšie" if len(apps) > 6 else "")
    short = f"{intro} Pasuje na: {fit}." if apps else intro

    params = OrderedDict([("Motocykel", list(dict.fromkeys(brands))),
                          ("Model", list(dict.fromkeys(f"{b} {m}" for b, m, _ in apps))),
                          ("Rok výroby", sorted({y for *_, ys in apps for y in ys}))])
    for k, v in (p.get("_params") or {}).items():
        params[k] = v if isinstance(v, list) else [v]
    rank = {c["ColorCode"]: black_rank(c["ColorCode"], color_sk(c)) for c in p.get("Colors", [])}
    imgs_all = sorted(p.get("Images", []), key=lambda i: (rank.get(i["ColorCode"], 0 if i["ColorCode"] == "090" else 3),
                                                          i["ColorCode"], i.get("OrderNumber") or 0))
    visible = [i for i in imgs_all if i.get("HiddenInWeb") != 1]
    images: list[str] = []          # fotky po farbách v poradí black_rank -> hlavná fotka je čierna, ak čierna existuje
    variants = []                   # (aj keď ju má Acerbis na webe skrytú – rozhodnutie 19. 12. 2026)
    for c in sorted(p.get("Colors", []), key=lambda c: rank[c["ColorCode"]]):
        cc = c["ColorCode"]
        # Acerbis niektoré farby označí HiddenInWeb=1 (Marketing Tool ich aj tak ukazuje) -> bez nich by variant
        # nemal fotku a Shoptet by namiesto dlaždíc zobrazil select. Skryté fotky len ako záloha pre danú farbu.
        own = [i["ImageUrl"] for i in visible if i["ColorCode"] == cc] or [i["ImageUrl"] for i in imgs_all if i["ColorCode"] == cc]
        images += [u for u in own if u not in images]
        variants.append((f"{code}.{cc}", color_sk(c), own[0] if own else None))
    # dve farby s rovnakým slovenským názvom (napr. 325 a 719 = čierna/zelená) -> Shoptet odmietne produkt
    # („duplicate parameters“) -> doplniť kód farby, rovnako ako pri migrácii 21. 12. 2026: „čierna/zelená (325)“
    names = Counter(n for _, n, _ in variants)
    variants = [(v, f"{n} ({v[len(code) + 1:]})" if names[n] > 1 else n, img) for v, n, img in variants]
    images += [u for u in dict.fromkeys(i["ImageUrl"] for i in visible) if u not in images]   # ostatné viditeľné fotky
    return dict(code=code, name=name, short=short, desc="".join(html), params=params, images=images, variants=variants,
                apps_key=tuple(sorted((b, m) for b, m, _ in apps)), en_name=p.get("ProductName_EN", ""),
                en_desc=(p.get("Description_EN") or "").lower())


def disambiguate(items: list[dict]) -> None:
    """Rovnaký názov pre 2 kódy (Acerbis má viac krytov na ten istý motocykel) -> doplniť rozlíšenie."""
    dup = {n for n, c in Counter(i["name"] for i in items).items() if c > 1}
    for it in items:
        if it["name"] in dup:
            en = it["en_name"].lower() + " " + it["en_desc"]
            hint = ("MX verzia" if "mx version" in en else "s hliníkovou doskou" if "alumin" in en
                    else "karbónový vzhľad" if "carbon look" in en else it["code"])
            it["name"] += f" – {hint}"


def to_xml(it: dict, guid: str | None, cat: dict, std: dict[str, str] | None = None,
           price: dict[str, str] | None = None, avail: dict[str, str] | None = None,
           variants: list | None = None) -> str:
    """std:   kód varianty -> štandardná cena na doplnenie (len varianty, ktoré ju v Shoptete nemajú),
    price: kód NOVÉHO varianty -> cena z www.acerbis.com (predajná aj štandardná; existujúce varianty nikdy),
    avail: kód varianty -> dostupnosť pri vypredaní (len sledované/schválené kódy, ostatné sa nemenia),
    variants: ktoré varianty poslať (default všetky); nový produkt -> VISIBILITY visible."""
    std, price, avail = std or {}, price or {}, avail or {}
    x = ["<SHOPITEM>"]
    if guid:
        x.append(f"<GUID>{guid}</GUID>")
    x.append(f"<NAME>{escape(it['name'])}</NAME>")
    x.append(f"<SHORT_DESCRIPTION><![CDATA[{it['short']}]]></SHORT_DESCRIPTION>")
    x.append(f"<DESCRIPTION><![CDATA[{it['desc']}]]></DESCRIPTION>")
    x.append("<MANUFACTURER>ACERBIS</MANUFACTURER>")
    # ">>" = Shoptet priradí len úrovne za ním -> produkt len v poslednej kategórii
    x.append(f'<CATEGORIES><CATEGORY id="{cat["shoptet_category_id"]}">{escape(cat["category_text"])}</CATEGORY>'
             f'<DEFAULT_CATEGORY id="{cat["shoptet_category_id"]}">{escape(cat["default_category"])}</DEFAULT_CATEGORY></CATEGORIES>')
    x.append("<IMAGES>" + "".join(f"<IMAGE>{escape(u)}</IMAGE>" for u in it["images"]) + "</IMAGES>")
    x.append("<INFORMATION_PARAMETERS>" + "".join(
        f"<INFORMATION_PARAMETER><NAME>{escape(k)}</NAME>" + "".join(f"<VALUE>{escape(v)}</VALUE>" for v in vs) + "</INFORMATION_PARAMETER>"
        for k, vs in it["params"].items() if vs) + "</INFORMATION_PARAMETERS>")
    if not guid:
        x.append("<VISIBILITY>visible</VISIBILITY>")     # nový produkt vzniká len s cenou -> hneď zverejnený
    x.append("<VARIANTS>")
    for vcode, col, img in (it["variants"] if variants is None else variants):
        pv = price.get(vcode)
        x.append(f"<VARIANT><CODE>{vcode}</CODE><PARAMETERS><PARAMETER><NAME>Farba</NAME><VALUE>{escape(col)}</VALUE>"
                 "</PARAMETER></PARAMETERS>"
                 + (f"<PRICE_VAT>{pv}</PRICE_VAT><STANDARD_PRICE>{pv}</STANDARD_PRICE>" if pv else
                    "<PRICE_VAT></PRICE_VAT>" + (f"<STANDARD_PRICE>{std[vcode]}</STANDARD_PRICE>" if vcode in std else ""))
                 + (f"<AVAILABILITY_OUT_OF_STOCK>{escape(avail[vcode])}</AVAILABILITY_OUT_OF_STOCK>" if vcode in avail else "")
                 + (f"<IMAGE_REF>{escape(img)}</IMAGE_REF>" if img else "") + "</VARIANT>")
    x.append("</VARIANTS></SHOPITEM>")
    return "".join(x)


def variant_price(vcode: str, code: str, prices: dict[str, str]) -> str | None:
    """Cena konkrétnej farby z www.acerbis.com; farba, ktorú web neukazuje, dostane cenu inej farby toho istého
    produktu (prices[code] = cena prvej farby na webe; rozhodnutie 22. 12. 2026 – farby jedného produktu majú na
    acerbis.com rovnakú cenu)."""
    if vcode in prices:
        return prices[vcode]
    return prices.get(code)


# ---------------------------------------------------------------- beh
def run_category(name: str, cat: dict, prods: dict[str, dict], shop: dict, translator, budget: Budget,
                 cache: dict[str, str], shop_std: dict[str, float] | None = None,
                 prices: dict[str, str] | None = None, state: dict | None = None,
                 acfg: dict | None = None, today: str = "", stock: set[str] | None = None,
                 web: dict[str, str] | None = None) -> dict:
    """web: ceny len z www.acerbis.com (bez cien z acerbis4you) – pri acfg["update_prices"] sa nimi prepíše predajná
    aj štandardná cena EXISTUJÚCICH variantov (rozhodnutie Filipa 22. 12. 2026: ceny podľa acerbis.com)."""
    prices = prices or {}
    state = state if state is not None else {}
    acfg = acfg or {"availability_on_request": "Na dotaz", "availability_supplier_stock": "Dostupnosť 5-7 dní"}
    today = today or date.today().isoformat()
    watch, avail = state.setdefault("watch", {}), state.setdefault("availability", {})
    if len(prods) < cat.get("min_items", 1):
        raise RuntimeError(f"{name}: z Acerbis prišlo len {len(prods)} produktov (min {cat['min_items']}) – výstup sa nezverejní")
    # preklad chýbajúcich odsekov – len produkty, ktoré do feedu naozaj pôjdu (existujúce alebo s cenou)
    def wanted(code: str, p: dict) -> bool:
        vs = [f"{code}.{c['ColorCode']}" for c in p.get("Colors", [])]
        return any(v in shop for v in vs) or any(variant_price(v, code, prices) for v in vs)
    missing = sorted({t for c, p in prods.items() if wanted(c, p) for t in paragraphs_en(p.get("Description_EN"))})
    missing = [t for t in missing if h(t) not in cache]
    todo = [t for t in missing if translator and budget.take(len(t))]
    if todo:
        for src, dst in zip(todo, translator.translate(todo, "text")):
            cache[h(src)] = dst

    items, waiting, skipped, conflicts = [], [], [], []
    for code, p in sorted(prods.items()):
        if not wanted(code, p):
            items.append({"code": code, "_no_price": True})
            continue
        if any(h(t) not in cache for t in paragraphs_en(p.get("Description_EN"))):
            waiting.append(code)            # čaká na preklad (limit) – zatiaľ sa nepošle
            continue
        items.append(build_item(code, p, cache, cat))
    no_price = [i["code"] for i in items if i.get("_no_price")]
    items = [i for i in items if not i.get("_no_price")]
    disambiguate(items)

    out, new, updated, std_filled, std_missing, price_changes = [], 0, 0, [], [], []
    new_variants, no_price_variants = [], []
    for it in items:
        hits = [shop[v[0]] for v in it["variants"] if v[0] in shop]
        if any(not is_var for _, is_var in hits):
            skipped.append(it["code"])          # farba je ešte samostatný produkt -> najprv migrácia
            continue
        guids = {g for g, _ in hits}
        if len(guids) > 1:
            conflicts.append(it["code"])        # farby rozdelené vo viacerých produktoch
            continue
        guid = guids.pop() if guids else None
        # nová farba (nie je v Shoptete) ide do feedu len s cenou z www.acerbis.com; existujúce farby vždy
        send, price = [], {}
        for v in it["variants"]:
            if v[0] in shop:
                send.append(v)
                wp = variant_price(v[0], it["code"], web) if (web is not None and acfg.get("update_prices")) else None
                if wp:
                    price[v[0]] = wp
                    old = (SHOP_INFO.get(v[0]) or ("", 0.0))[1]
                    if abs(old - float(wp)) >= 0.01:
                        price_changes.append({"code": v[0], "old": round(old, 2), "new": float(wp)})
                continue
            pv = variant_price(v[0], it["code"], prices)
            if not pv:
                no_price_variants.append(v[0])
                continue
            send.append(v)
            price[v[0]] = pv
            new_variants.append(v[0])
            if v[0] not in watch and v[0] not in avail:
                kind = "nový produkt" if guid is None else "nová farba"
                if stock is not None and v[0] in stock:     # dodávateľ ju už má -> 5-7 dní, netreba sledovať
                    avail[v[0]] = acfg["availability_supplier_stock"]
                    log(state, today, f"{kind} (skladom u dodávateľa)", v[0])
                else:                                       # novinka -> sledovať, kým ju dodávateľ prvýkrát nemá
                    watch[v[0]] = {"since": today, "product": it["code"]}
                    avail[v[0]] = acfg["availability_on_request"]
                    log(state, today, kind, v[0])
        if not send:
            continue
        new += guid is None
        updated += guid is not None
        std = {}
        for vcode, *_ in send:                  # štandardná cena len tam, kde v Shoptete chýba – existujúcu neprepisuje
            if vcode in price:
                continue
            pv = variant_price(vcode, it["code"], prices)
            if pv and not (shop_std or {}).get(vcode):
                std[vcode] = pv
        std_filled.extend(std)
        if any(not (shop_std or {}).get(v) and v not in price and not variant_price(v, it["code"], prices)
               for v, *_ in send):
            std_missing.append(it["code"])
        out.append(to_xml(it, guid, cat, std, price, avail, send))

    return {"category": name, "acerbis_products": len(prods), "in_feed": len(out), "updated": updated, "new": new,
            "new_variants": new_variants, "waiting_price": no_price, "waiting_price_variants": no_price_variants,
            "translated_now": len(todo), "chars_now": sum(map(len, todo)), "waiting_translation": waiting,
            "skipped_not_migrated": skipped, "conflicts": conflicts,
            "std_price_filled": std_filled, "std_price_unknown": std_missing, "price_changes": price_changes,
            "_items": out}


def write_price_compare(allv: dict[str, tuple[str, str]], a4y: dict[str, str], web: dict[str, str]) -> None:
    """public/acerbis-ceny.csv: ceny www.acerbis.com vs. acerbis4you pre farby, ktoré má dodávateľ skladom
    (verejný katalóg acerbis4you ukazuje len tovar skladom). Názov zo Shoptetu, inak anglický z Acerbis."""
    import csv
    OUT_DIR.mkdir(exist_ok=True)
    with open(OUT_DIR / "acerbis-ceny.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["Kód", "Názov produktu", "Cena acerbis.com", "Cena acerbis4you", "Rozdiel €", "Rozdiel %", "Cena na e-shope"])
        for v in sorted(a4y):
            code, en = allv.get(v, (v.split(".", 1)[0], ""))
            name, shop_price = SHOP_INFO.get(v, (en, 0.0))
            wp, ap = variant_price(v, code, web), a4y.get(v) or ""
            diff = pct = ""
            if wp and ap:
                diff = f"{float(ap) - float(wp):.2f}"
                pct = f"{(float(ap) / float(wp) - 1) * 100:.1f}"
            w.writerow([v, name or en, wp or "", ap, diff, pct, f"{shop_price:.2f}" if shop_price else ""])


def write_feed(items: list[str]) -> None:
    OUT_DIR.mkdir(exist_ok=True)
    (OUT_DIR / FEED_FILE).write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<SHOP>\n' + "\n".join(items) + "\n</SHOP>\n", "utf-8")


def keep_previous() -> bool:
    """Keď nevyšla žiadna kategória, ponechá na GitHub Pages poslednú dobrú verziu feedu (inak by Shoptet dostal 404)."""
    try:
        r = requests.get(f"{PAGES}/{FEED_FILE}", timeout=60)
        if r.ok and b"<SHOP>" in r.content:
            OUT_DIR.mkdir(exist_ok=True)
            (OUT_DIR / FEED_FILE).write_bytes(r.content)
            return True
    except requests.RequestException:
        pass
    return False


def main() -> int:
    conf = yaml.safe_load((ROOT / "config.yaml").read_text("utf-8"))
    tcfg, acfg = conf["translation"], conf["acerbis"]
    token, shop_url = os.environ.get("ACERBIS_TOKEN", ""), os.environ.get("SHOPTET_EXPORT_URL", "")
    key = os.environ.get("GOOGLE_TRANSLATE_KEY", "")
    if not shop_url:
        print("Acerbis: chýba secret SHOPTET_EXPORT_URL – preskočené")
        return 0
    translator = GoogleTranslate(key, "EN", "SK") if key else None
    CACHE_DIR.mkdir(exist_ok=True)
    budget = Budget(tcfg["max_chars_per_run"], tcfg["max_chars_per_month"], CACHE_DIR / "_usage.json")
    cache_file = CACHE_DIR / "acerbis.json"
    cache = json.loads(cache_file.read_text("utf-8")) if cache_file.exists() else {}
    price_file = CACHE_DIR / "acerbis_prices.json"
    store = json.loads(price_file.read_text("utf-8")) if price_file.exists() else {}
    refresh_days = int(acfg.get("std_price", {}).get("refresh_days", 7))
    try:
        shop, shop_cats, shop_std = fetch_shop(shop_url, acfg["shoptet_manufacturer_id"])
    except Exception as e:                      # export Shoptetu nedostupný (napr. 403 pri častom sťahovaní)
        report = [{"error": f"Shoptet export: {safe_err(e)}"}, {"kept_previous": keep_previous()}]
        print(json.dumps(report, ensure_ascii=False, indent=2))
        OUT_DIR.mkdir(exist_ok=True)
        (OUT_DIR / "acerbis-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
        return 1

    state_file = CACHE_DIR / "acerbis_state.json"
    state = json.loads(state_file.read_text("utf-8")) if state_file.exists() else {}
    today = date.today().isoformat()
    report, failed, items, ok, seen, mismatch = [], False, [], 0, set(), False

    # 1) kategórie: kontrola názvu, ceny z webu, data z Marketing Tool
    fetched: dict[str, dict] = {}
    for name in list(acfg["categories"]):
        cat = acfg["categories"][name]
        try:
            check_category(name, cat, shop_cats)
            web_err = web_prices(name, cat, store, refresh_days, today)
            prods = fetch_sources(cat, token)
            fetched[name] = {"prods": prods, "web_err": web_err}
        except CategoryMismatch as e:           # nesedí názov kategórie -> STOP pre túto kategóriu, mail
            report.append({"category": name, "error": safe_err(e), "category_mismatch": True})
            failed = mismatch = True
        except Exception as e:                  # zlá kategória: jej produkty sa v tomto behu len neaktualizujú
            report.append({"category": name, "error": safe_err(e)})
            failed = True

    # 2) sklad u dodávateľa – sledované novinky a všetky farby, ktoré v Shoptete ešte nie sú (1 požiadavka na 50 kódov)
    prices = store.get("prices", {})
    cand = set(state.get("watch", {}))
    allv: dict[str, tuple[str, str]] = {}           # všetky farby Acerbis -> (kód produktu, EN názov) pre porovnanie cien
    for f in fetched.values():
        for code, p in f["prods"].items():
            for c in p.get("Colors", []):
                v = f"{code}.{c['ColorCode']}"
                allv[v] = (code, p.get("ProductName_EN") or "")
                if v not in shop:
                    cand.add(v)
    stock, stock_err, a4y_priced = None, None, []
    if cand or allv:
        try:
            sp = a4y_stock(sorted(cand | set(allv)))   # všetky farby: aj porovnanie cien acerbis.com vs acerbis4you
            stock = set(sp)
            # produkt, ktorý www.acerbis.com vôbec nepredáva, ale dodávateľ ho má skladom -> cena z acerbis4you
            # (len skladové farby; rozhodnutie 22. 12. 2026)
            prices = dict(prices)
            for v, pv in sp.items():
                if v not in shop and pv and not variant_price(v, v.split(".", 1)[0], store.get("prices", {})):
                    prices[v] = pv
                    a4y_priced.append(v)
        except Exception as e:                  # dodávateľ nedostupný -> dostupnosti sa dnes nemenia
            stock_err = safe_err(e)
    watch_res = update_watch(state, stock, acfg, today)
    if stock is not None:
        write_price_compare(allv, sp, store.get("prices", {}))

    # 3) feed
    for name, f in fetched.items():
        cat = acfg["categories"][name]
        try:
            r = run_category(name, cat, f["prods"], shop, translator, budget, cache, shop_std, prices,
                             state, acfg, today, stock, store.get("prices", {}))
            if f["web_err"]:
                r["web_prices_error"] = f["web_err"]   # len upozornenie v reporte, feed sa zverejní s cenami z cache
            for x in r.pop("_items"):            # ten istý kód v 2 kategóriách -> do feedu len raz
                m = re.search(r"<CODE>([^<.]+)\.", x)
                if m and m.group(1) in seen:
                    continue
                seen.add(m.group(1) if m else x)
                items.append(x)
            ok += 1
            report.append(r)
            if r["conflicts"]:
                failed = True                   # upozornenie mailom z GitHubu
        except Exception as e:
            report.append({"category": name, "error": safe_err(e)})
            failed = True
    report.append({"supplier_stock": {"checked": len(cand), "in_stock": len(stock or ()), "error": stock_err,
                                      "priced_from_supplier": sorted(a4y_priced),
                                      "watching": sorted(state.get("watch", {})), **watch_res}})
    if ok or mismatch:
        # pri nesediacej kategórii sa NESMIE ponechať starý feed (mal by starý názov -> duplicitná kategória);
        # zverejní sa feed len s overenými kategóriami (aj prázdny) -> Shoptet nič nezmení
        write_feed(items)
    else:
        report.append({"kept_previous": keep_previous()})
    report.append({"feed": FEED_FILE, "products": len(items)})
    cache_file.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), "utf-8")
    price_file.write_text(json.dumps(store, ensure_ascii=False, indent=0, sort_keys=True), "utf-8")
    state_file.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True), "utf-8")
    budget.save()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    OUT_DIR.mkdir(exist_ok=True)
    (OUT_DIR / "acerbis-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
