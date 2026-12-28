"""Týždenná kontrola odkazov v Google feede fullgas.shop (len čítanie, nič nemení).

  python -m kontrola.odkazy                 -> odkazy-report.md + odkazy-report.json
  python -m kontrola.odkazy zoznam.txt      -> to isté pre odkazy zo súboru (1 na riadok, na skúšanie)

Zdroj odkazov: výstup projektu „Google Nákupy [sk]“ v Mergade (to isté číta Google pre reklamu).
Varianty jedného produktu (?variantId=…) sa kontrolujú ako jedna stránka.
Ide sa pomaly, po jednej stránke. Keď e-shop odpovie 403/429 (blokovanie), kontrola sa zastaví a neskúša to dookola.
"""
from __future__ import annotations

import json
import os
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import requests

PROJECT_ID = 190125                      # Mergado: Google Nákupy [sk]
SHOP = "https://www.fullgas.shop"
MIN_LINKS = 1000                         # menej = feed je chybný, výsledok by nič neznamenal
DELAY = 0.6                              # pauza medzi stránkami (s)
MAX_BLOCKED = 5                          # toľko 403/429 po sebe = e-shop nás blokuje -> koniec
MAX_SECONDS = 5 * 3600                   # GitHub ukončí beh po 6 h
UA = "KTZ-kontrola-odkazov/1.0 (+https://github.com/ktzeurope/ktz-feeds)"
G = "{http://base.google.com/ns/1.0}"


def feed_xml(token: str) -> bytes:
    """Stiahne výstupný feed. Adresa feedu sa nikde nevypisuje (repo aj logy sú verejné)."""
    try:
        r = requests.get(f"https://api.mergado.com/projects/{PROJECT_ID}/",
                         headers={"Authorization": f"Bearer {token}"}, timeout=60)
        r.raise_for_status()
        j = r.json()
        slug = (j.get("data") or j)["slug"]
        r = requests.get(f"https://feeds.mergado.com/{slug}.xml", timeout=300)
        r.raise_for_status()
        return r.content
    except requests.RequestException as e:
        code = getattr(e.response, "status_code", None)
        raise SystemExit(f"Feed z Mergada sa nepodarilo načítať ({type(e).__name__}, HTTP {code})") from None


def page_url(link: str) -> str:
    p = urlsplit(link.strip())
    return urlunsplit((p.scheme, p.netloc, p.path, "", ""))


def parse_feed(xml: bytes) -> dict[str, dict]:
    """stránka -> {"title", "ids": [...]}"""
    pages: dict[str, dict] = {}
    root = ET.fromstring(xml)
    items = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] in ("item", "entry")]
    for it in items:
        def val(name):
            for tag in (name, G + name, "{http://www.w3.org/2005/Atom}" + name):
                el = it.find(tag)
                if el is not None:
                    return (el.text or el.get("href") or "").strip()
            return ""
        link = val("link")
        if link:
            pages.setdefault(page_url(link), {"title": val("title"), "ids": []})["ids"].append(val("id"))
    return pages


def status(s: requests.Session, url: str) -> tuple[int, str]:
    """(kód, cieľ presmerovania). HEAD e-shop odmieta (403), preto GET bez čítania tela. Chyba siete = 0."""
    try:
        with s.get(url, stream=True, allow_redirects=False, timeout=30) as r:
            return r.status_code, r.headers.get("Location", "")
    except requests.RequestException:
        return 0, ""


def check(pages, get, delay=DELAY, max_seconds=MAX_SECONDS, clock=time.monotonic, sleep=time.sleep) -> dict:
    res = {"checked": 0, "total": len(pages), "missing": [], "redirect": [], "other": [], "stopped": ""}
    start, blocked, suspicious = clock(), 0, []
    for url in pages:
        if clock() - start > max_seconds:
            res["stopped"] = "vypršal čas behu"
            break
        code, loc = get(url)
        if code in (403, 429):
            blocked += 1
            if blocked >= MAX_BLOCKED:
                res["stopped"] = f"e-shop kontrolu zablokoval (HTTP {code})"
                break
            suspicious.append(url)
        else:
            blocked = 0
            res["checked"] += 1
            if code in (301, 302, 307, 308):
                res["redirect"].append({"url": url, "to": loc})
            elif code != 200:
                suspicious.append(url)
        if res["checked"] % 500 == 0 and code == 200:
            print(f"{res['checked']}/{len(pages)}, podozrivých {len(suspicious)}", flush=True)
        sleep(delay)
    # druhý pokus: chvíľkový výpadok sa nehlási ako chyba
    if suspicious and "zablokoval" not in res["stopped"]:
        sleep(delay * 50)
        for url in suspicious:
            code, loc = get(url)
            if code in (404, 410):
                res["missing"].append({"url": url, "code": code})
            elif code in (301, 302, 307, 308):
                res["redirect"].append({"url": url, "to": loc})
            elif code != 200:
                res["other"].append({"url": url, "code": code})
            sleep(delay)
    else:
        res["other"] += [{"url": u, "code": None} for u in suspicious]
    return res


def report_md(res: dict, pages: dict) -> str:
    def row(x, extra=""):
        p = pages.get(x["url"], {})
        ids = ", ".join(f"`{i}`" for i in p.get("ids", [])[:3] if i)
        return f"- {p.get('title') or '?'} ({ids}){extra}: {x['url']}"

    md = [f"Skontrolovaných stránok: **{res['checked']} z {res['total']}**. Nič sa nezmenilo, je to len výpis.", ""]
    if res["stopped"]:
        md += [f"> **Kontrola nie je úplná:** {res['stopped']}.", ""]
    for key, name, extra in (
            ("missing", "Stránka neexistuje (404)", lambda x: ""),
            ("redirect", "Presmerované – feed má starú adresu", lambda x: f" → {x['to']}"),
            ("other", "Iná chyba alebo neoverené", lambda x: f" (HTTP {x['code'] or '?'})")):
        md.append(f"## {name}: {len(res[key])}")
        md += [row(x, extra(x)) for x in res[key][:150]] or ["- žiadne"]
        if len(res[key]) > 150:
            md.append(f"- … a ďalších {len(res[key]) - 150}")
        md.append("")
    return "\n".join(md)


def main(argv: list[str]) -> int:
    if len(argv) > 1:
        pages = {page_url(l): {"title": "", "ids": []} for l in Path(argv[1]).read_text("utf-8").split()}
    else:
        token = os.environ.get("MERGADO_TOKEN", "")
        if not token:
            raise SystemExit("Chýba MERGADO_TOKEN")
        pages = parse_feed(feed_xml(token))
        if len(pages) < MIN_LINKS:
            raise SystemExit(f"Feed má len {len(pages)} stránok (min {MIN_LINKS}) – kontrola sa nespustí")
    print(f"Stránok na kontrolu: {len(pages)}", flush=True)
    s = requests.Session()
    s.headers["User-Agent"] = UA
    # poistka: overí, že sa 200 a 404 dajú rozoznať, inak by výsledok klamal
    ok, bad = status(s, SHOP + "/")[0], status(s, SHOP + "/kontrola-neexistujuca-stranka/")[0]
    if (ok, bad) != (200, 404):
        res = {"checked": 0, "total": len(pages), "missing": [], "redirect": [], "other": [],
               "stopped": f"e-shop neodpovedá normálne (titulka HTTP {ok}, skúšobná neexistujúca stránka HTTP {bad})"}
    else:
        res = check(pages, lambda u: status(s, u))
    Path("odkazy-report.md").write_text(report_md(res, pages), "utf-8")
    Path("odkazy-report.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    problems = len(res["missing"]) + len(res["redirect"]) + len(res["other"])
    print(f"404: {len(res['missing'])} | presmerované: {len(res['redirect'])} | iné: {len(res['other'])} | {res['stopped'] or 'úplná kontrola'}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write(f"hlasit={'true' if problems or res['stopped'] else 'false'}\npocet404={len(res['missing'])}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
