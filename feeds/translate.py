"""Fáza 1: preklady pre Mergado.

Pre každý feed z config.yaml:
  1. stiahne vstupný XML feed,
  2. preloží iba texty, ktoré ešte nie sú v cache (cache/<feed>.json),
  3. zapíše public/<feed>-preklady.csv (ID + preložené polia) pre Mergado pravidlo „Import dátového súboru“.

Spustenie lokálne:  FEED_YCF_URL=... GOOGLE_TRANSLATE_KEY=... python -m feeds.translate
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sys
from pathlib import Path

import requests
import yaml
from lxml import etree

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"
OUT_DIR = ROOT / "public"


def h(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def load_feed(cfg: dict) -> bytes:
    url = os.environ.get(cfg["url_env"], "")
    if url.startswith("file://"):
        return Path(url[7:]).read_bytes()
    if not url:
        raise SystemExit(f"Chýba premenná {cfg['url_env']}")
    r = requests.get(url, timeout=300)
    r.raise_for_status()
    return r.content


def parse_items(xml: bytes, cfg: dict) -> list[dict]:
    items = []
    for _, el in etree.iterparse(io.BytesIO(xml), tag=cfg["item_tag"], huge_tree=True):
        idf = cfg["id_field"]
        ids = [el.get(idf[1:]) if idf.startswith("@") else el.findtext(idf)]
        if cfg.get("variant_path"):  # varianty majú v Mergade vlastnú položku s vlastným kódom
            ids += [v.findtext(idf) for v in el.findall(cfg["variant_path"])]
        ids = [i.strip() for i in ids if i and i.strip()]
        if ids:
            fields = {f: (el.findtext(f) or "").strip() for f in cfg["translate_fields"]}
            items += [{"id": i, **fields} for i in ids]
        el.clear()
    return items


class DeepL:
    def __init__(self, key: str, source: str, target: str):
        free = key.endswith(":fx")
        self.url = f"https://api{'-free' if free else ''}.deepl.com/v2/translate"
        self.key, self.source, self.target = key, source, target

    def translate(self, texts: list[str]) -> list[str]:
        out = []
        for i in range(0, len(texts), 50):
            batch = texts[i:i + 50]
            r = requests.post(
                self.url,
                headers={"Authorization": f"DeepL-Auth-Key {self.key}"},
                json={"text": batch, "source_lang": self.source, "target_lang": self.target,
                      "tag_handling": "html", "preserve_formatting": True},
                timeout=120,
            )
            r.raise_for_status()
            out += [t["text"] for t in r.json()["translations"]]
        return out


class GoogleTranslate:
    """Google Cloud Translation API v2 (rovnaký prekladač, aký používal Mergado Translate)."""
    URL = "https://translation.googleapis.com/language/translate/v2"

    def __init__(self, key: str, source: str, target: str):
        self.key, self.source, self.target = key, source.lower(), target.lower()

    def translate(self, texts: list[str]) -> list[str]:
        out = []
        for i in range(0, len(texts), 100):
            batch = texts[i:i + 100]
            r = requests.post(self.URL, params={"key": self.key},
                              json={"q": batch, "source": self.source, "target": self.target, "format": "html"},
                              timeout=120)
            r.raise_for_status()
            out += [t["translatedText"] for t in r.json()["data"]["translations"]]
        return out


def run_feed(name: str, cfg: dict, tcfg: dict, translator, budget: list[int]) -> dict:
    items = parse_items(load_feed(cfg), cfg)
    if len(items) < cfg.get("min_items", 1):
        raise RuntimeError(f"{name}: len {len(items)} položiek (min {cfg['min_items']}) – výstup sa nezverejní")

    cache_file = CACHE_DIR / f"{name}.json"
    cache: dict[str, str] = json.loads(cache_file.read_text("utf-8")) if cache_file.exists() else {}

    missing = sorted({it[f] for it in items for f in cfg["translate_fields"] if it[f] and h(it[f]) not in cache})
    todo, skipped = [], 0
    for text in missing:
        if translator and budget[0] - len(text) >= 0:
            todo.append(text)
            budget[0] -= len(text)
        else:
            skipped += 1
    if todo:
        for src, dst in zip(todo, translator.translate(todo)):
            cache[h(src)] = dst
        cache_file.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), "utf-8")

    OUT_DIR.mkdir(exist_ok=True)
    with open(OUT_DIR / f"{name}-preklady.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["ID", *cfg["translate_fields"]])
        rows = 0
        for it in items:
            vals = [cache.get(h(it[f]), "") if it[f] else "" for f in cfg["translate_fields"]]
            if any(vals):
                w.writerow([it["id"], *vals])
                rows += 1
    return {"feed": name, "items": len(items), "translated_now": len(todo), "waiting": skipped, "csv_rows": rows}


def main() -> int:
    conf = yaml.safe_load((ROOT / "config.yaml").read_text("utf-8"))
    tcfg = conf["translation"]
    providers = {"google": (GoogleTranslate, "GOOGLE_TRANSLATE_KEY"), "deepl": (DeepL, "DEEPL_API_KEY")}
    cls, env = providers.get(tcfg["provider"], (None, ""))
    key = os.environ.get(env, "") if env else ""
    translator = cls(key, tcfg["source_lang"], tcfg["target_lang"]) if cls and key else None
    budget = [tcfg["max_chars_per_run"]]
    only = sys.argv[1:] or list(conf["feeds"])
    CACHE_DIR.mkdir(exist_ok=True)

    report, failed = [], False
    for name in only:
        try:
            report.append(run_feed(name, conf["feeds"][name], tcfg, translator, budget))
        except Exception as e:  # jeden zlý feed nezastaví ostatné
            report.append({"feed": name, "error": str(e)})
            failed = True
    print(json.dumps(report, ensure_ascii=False, indent=2))
    OUT_DIR.mkdir(exist_ok=True)
    (OUT_DIR / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
