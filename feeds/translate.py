"""Preklady CS -> SK pre Mergado (náhrada Mergado Translate).

Pre každý feed z config.yaml:
  1. cez Mergado API (token len na čítanie) načíta produkty projektu – český vstup aj výstup,
  2. hotové preklady z výstupu Mergada prevezme do cache (bez volania Googlu) – len pri poliach v `seed_fields`,
  3. preloží iba texty, ktoré v cache ešte nie sú (nové / zmenené), s limitom na beh aj na mesiac,
  4. zapíše public/<feed>-preklady.csv (CODE + preložené polia) pre Mergado pravidlo „Import dátového súboru“.

Spustenie:  MERGADO_TOKEN=... GOOGLE_TRANSLATE_KEY=... python -m feeds.translate
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import html
import json
import os
import sys
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"
OUT_DIR = ROOT / "public"
API = "https://api.mergado.com"


def h(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def fetch_products(project_id: int, token: str, page: int = 100) -> list[dict]:
    """Všetky produkty projektu: [{'input': {...}, 'output': {...}}]."""
    out, offset = [], 0
    while True:
        r = requests.get(f"{API}/projects/{project_id}/products/",
                         params={"limit": page, "offset": offset},
                         headers={"Authorization": f"Bearer {token}"}, timeout=120)
        r.raise_for_status()
        j = r.json()
        batch = j.get("data", [])
        out += [{"input": p.get("input_data") or {}, "output": p.get("data") or {}} for p in batch]
        offset += len(batch)
        if not batch or offset >= j.get("total_results", 0):
            return out


class GoogleTranslate:
    """Google Cloud Translation API v2 (rovnaký prekladač, aký používal Mergado Translate)."""
    URL = "https://translation.googleapis.com/language/translate/v2"

    def __init__(self, key: str, source: str, target: str):
        self.key, self.source, self.target = key, source.lower(), target.lower()

    def translate(self, texts: list[str], fmt: str = "html") -> list[str]:
        out = []
        for i in range(0, len(texts), 100):
            batch = texts[i:i + 100]
            r = requests.post(self.URL, params={"key": self.key},
                              json={"q": batch, "source": self.source, "target": self.target, "format": fmt},
                              timeout=120)
            r.raise_for_status()
            out += [t["translatedText"] for t in r.json()["data"]["translations"]]
        return out


class Budget:
    """Poistka proti účtu: limit znakov na jeden beh aj na kalendárny mesiac (cache/_usage.json)."""

    def __init__(self, per_run: int, per_month: int, path: Path):
        self.path, self.month = path, dt.date.today().strftime("%Y-%m")
        usage = json.loads(path.read_text("utf-8")) if path.exists() else {}
        used = usage.get(self.month, 0)
        self.usage = usage
        self.left = max(0, min(per_run, per_month - used))

    def take(self, n: int) -> bool:
        if n > self.left:
            return False
        self.left -= n
        self.usage[self.month] = self.usage.get(self.month, 0) + n
        return True

    def save(self):
        self.path.write_text(json.dumps(self.usage, indent=1, sort_keys=True), "utf-8")


def run_feed(name: str, cfg: dict, products: list[dict], translator, budget: Budget) -> dict:
    fields = cfg["translate_fields"]
    text_fields = set(cfg.get("text_fields", []))   # obyčajný text (názvy) – bez HTML entít
    seed = cfg.get("seed_fields") or {}
    if isinstance(seed, list):          # rovnaký názov poľa na vstupe aj výstupe
        seed = {f: f for f in seed}
    if len(products) < cfg.get("min_items", 1):
        raise RuntimeError(f"{name}: len {len(products)} položiek (min {cfg['min_items']}) – výstup sa nezverejní")

    cache_file = CACHE_DIR / f"{name}.json"
    cache: dict[str, str] = json.loads(cache_file.read_text("utf-8")) if cache_file.exists() else {}

    # 1) prevzatie hotových prekladov z výstupu Mergada (zadarmo)
    seeded = 0
    for p in products:
        for f_in, f_out in seed.items():
            src, dst = (p["input"].get(f_in) or "").strip(), (p["output"].get(f_out) or "").strip()
            if src and dst and h(src) not in cache:
                cache[h(src)] = dst
                seeded += 1

    # 2) preklad len nových / zmenených textov
    plain = {(p["input"].get(f) or "").strip() for p in products for f in fields if f in text_fields}
    missing = sorted({(p["input"].get(f) or "").strip() for p in products for f in fields} - {""})
    missing = [t for t in missing if h(t) not in cache]
    todo, waiting = [], 0
    for text in missing:
        if translator and budget.take(len(text)):
            todo.append(text)
        else:
            waiting += 1
    for fmt, group in (("text", [t for t in todo if t in plain]), ("html", [t for t in todo if t not in plain])):
        if group:
            for src, dst in zip(group, translator.translate(group, fmt)):
                cache[h(src)] = dst
    if todo or seeded:
        cache_file.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), "utf-8")

    # 3) CSV pre Mergado import, párovanie podľa id_field (CODE / ITEM_ID)
    OUT_DIR.mkdir(exist_ok=True)
    rows, id_field = 0, cfg.get("id_field", "CODE")
    with open(OUT_DIR / f"{name}-preklady.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow([id_field, *fields])
        for p in products:
            code = (p["input"].get(id_field) or "").strip()
            vals = [cache.get(h(t), "") if (t := (p["input"].get(f) or "").strip()) else "" for f in fields]
            vals = [html.unescape(v) if f in text_fields else v for f, v in zip(fields, vals)]
            if code and any(vals):
                w.writerow([code, *vals])
                rows += 1
    return {"feed": name, "items": len(products), "seeded": seeded, "translated_now": len(todo),
            "chars_now": sum(map(len, todo)), "waiting": waiting, "csv_rows": rows}


def main() -> int:
    conf = yaml.safe_load((ROOT / "config.yaml").read_text("utf-8"))
    tcfg = conf["translation"]
    key, token = os.environ.get("GOOGLE_TRANSLATE_KEY", ""), os.environ.get("MERGADO_TOKEN", "")
    if not token:
        raise SystemExit("Chýba MERGADO_TOKEN")
    translator = GoogleTranslate(key, tcfg["source_lang"], tcfg["target_lang"]) if key else None
    CACHE_DIR.mkdir(exist_ok=True)
    budget = Budget(tcfg["max_chars_per_run"], tcfg["max_chars_per_month"], CACHE_DIR / "_usage.json")

    report, failed = [], False
    for name in sys.argv[1:] or list(conf["feeds"]):
        cfg = conf["feeds"][name]
        try:
            report.append(run_feed(name, cfg, fetch_products(cfg["mergado_project"], token), translator, budget))
        except Exception as e:  # jeden zlý feed nezastaví ostatné
            report.append({"feed": name, "error": str(e)})
            failed = True
    budget.save()
    report.append({"month_chars_used": budget.usage.get(budget.month, 0), "month_limit": tcfg["max_chars_per_month"]})
    print(json.dumps(report, ensure_ascii=False, indent=2))
    OUT_DIR.mkdir(exist_ok=True)
    (OUT_DIR / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
