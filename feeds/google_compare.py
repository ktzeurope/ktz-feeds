"""Porovnanie public/google.xml s výstupom Mergada (Google Nákupy) → public/google-porovnanie.json."""
import collections
import json
import sys
import urllib.request

from lxml import etree

G = "{http://base.google.com/ns/1.0}"
MERGADO = "https://feeds.mergado.com/fullgas-shop-google-nakupy-sk-e7b66315b4709131e1a4844b4cdf9bab.xml"


def items(src):
    tree = etree.parse(src) if not src.startswith("http") else etree.parse(urllib.request.urlopen(src, timeout=600))
    out = {}
    for it in tree.iter("item"):
        d = collections.defaultdict(list)
        for ch in it:
            name = ("g:" if ch.tag.startswith(G) else "") + etree.QName(ch).localname
            if len(ch):
                val = " | ".join(f"{etree.QName(c).localname}={(c.text or '').strip()}" for c in ch)
            else:
                val = (ch.text or "").strip()
            d[name].append(val)
        out[d["g:id"][0]] = {k: sorted(v) if k in ("g:shipping", "g:product_detail", "g:additional_image_link") else v for k, v in d.items()}
    return out


def compare(ours="public/google.xml", theirs=MERGADO, out="public/google-porovnanie.json", ignore=("count", "Issue_title")):
    a, b = items(ours), items(theirs)
    only_a = sorted(set(a) - set(b))
    only_b = sorted(set(b) - set(a))
    diffs = collections.defaultdict(list)
    for i in set(a) & set(b):
        for k in set(a[i]) | set(b[i]):
            if k in ignore:
                continue
            if a[i].get(k) != b[i].get(k):
                diffs[k].append({"id": i, "my": a[i].get(k), "mergado": b[i].get(k)})
    res = {
        "my": len(a), "mergado": len(b), "spolu": len(set(a) & set(b)),
        "len_u_nas": only_a, "len_v_mergade": only_b,
        "rozdiely_pocet": {k: len(v) for k, v in sorted(diffs.items())},
        "rozdiely": {k: v[:30] for k, v in diffs.items()},
    }
    json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"Google porovnanie: my {len(a)}, Mergado {len(b)}, len u nás {len(only_a)}, len v Mergade {len(only_b)}")
    print("rozdiely:", res["rozdiely_pocet"])
    return res


if __name__ == "__main__":
    compare(*sys.argv[1:])
