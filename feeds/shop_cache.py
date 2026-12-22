"""Export Shoptetu (SHOPTET_EXPORT_URL) sa sťahuje max. 1× denne (22. 12. 2026).

Shoptet pri častom sťahovaní exportu vráti 403 a treba generovať nový hash. Workflow preto export stiahne len v prvom
behu dňa do súboru `shoptet-export.xml` (actions/cache, kľúč = dátum UTC) a tento modul podstrčí ten súbor namiesto
HTTP požiadavky na SHOPTET_EXPORT_URL. Ostatné požiadavky (Acerbis, acerbis.com, acerbis4you) idú normálne.

Spustenie:  python -m feeds.shop_cache feeds.acerbis [argumenty...]
"""
from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path

import requests

CACHE = Path(os.environ.get("SHOPTET_EXPORT_FILE", "shoptet-export.xml"))
_orig_get = requests.get


def _get(url, *args, **kwargs):
    shop = os.environ.get("SHOPTET_EXPORT_URL", "")
    if shop and str(url).startswith(shop):
        if not CACHE.exists() or CACHE.stat().st_size < 1000:
            raise RuntimeError("Shoptet export: dnešný súbor chýba (sťahuje sa len 1× denne) – beh preskočený, ostane posledný feed")
        r = requests.models.Response()
        r.status_code = 200
        r._content = CACHE.read_bytes()
        r.url = str(url)
        r.encoding = "utf-8"
        return r
    return _orig_get(url, *args, **kwargs)


requests.get = _get

if __name__ == "__main__":
    mod = sys.argv[1]
    sys.argv = [mod] + sys.argv[2:]
    runpy.run_module(mod, run_name="__main__", alter_sys=True)
