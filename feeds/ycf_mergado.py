"""Čítanie Mergado projektu YCF new cez API (len na porovnanie počas prechodu na GitHub)."""
import os

import requests

API = "https://api.mergado.com"
PROJECT = 336669


def load():
    auth = {"Authorization": "Bearer " + os.environ["MERGADO_TOKEN"]}
    proj = requests.get(f"{API}/projects/{PROJECT}/", headers=auth, timeout=60).json()
    out, off = [], 0
    while True:
        j = requests.get(f"{API}/projects/{PROJECT}/products/", params={"limit": 100, "offset": off},
                         headers=auth, timeout=120).json()
        b = j.get("data", [])
        out += b
        off += len(b)
        if not b or off >= j.get("total_results", 0):
            return proj, out


def load_url():
    """URL feedu dodávateľa z Mergado projektu (kým nie je nastavený secret YCF_FEED_URL)."""
    auth = {"Authorization": "Bearer " + os.environ["MERGADO_TOKEN"]}
    return requests.get(f"{API}/projects/{PROJECT}/", headers=auth, timeout=60).json()["url"]
