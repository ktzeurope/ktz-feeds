import feeds.translate as t

XML = b"""<?xml version="1.0" encoding="utf-8"?><SHOP>
<SHOPITEM id="1"><NAME>Zadni kolo</NAME><SHORT_DESCRIPTION>Kratky popis</SHORT_DESCRIPTION><DESCRIPTION>&lt;p&gt;Popis&lt;/p&gt;</DESCRIPTION></SHOPITEM>
<SHOPITEM id="2"><NAME>Predni kolo</NAME><SHORT_DESCRIPTION></SHORT_DESCRIPTION><DESCRIPTION>&lt;p&gt;Popis&lt;/p&gt;</DESCRIPTION></SHOPITEM>
</SHOP>"""


class Fake:
    def translate(self, texts):
        return ["SK:" + x for x in texts]


def test_run(tmp_path, monkeypatch):
    f = tmp_path / "in.xml"; f.write_bytes(XML)
    monkeypatch.setenv("FEED_X", "file://" + str(f))
    monkeypatch.setattr(t, "CACHE_DIR", tmp_path / "cache"); monkeypatch.setattr(t, "OUT_DIR", tmp_path / "out")
    (tmp_path / "cache").mkdir()
    cfg = {"url_env": "FEED_X", "item_tag": "SHOPITEM", "id_field": "@id",
           "translate_fields": ["NAME", "SHORT_DESCRIPTION", "DESCRIPTION"], "min_items": 2}
    r = t.run_feed("x", cfg, {}, Fake(), [10000])
    assert r["translated_now"] == 4  # duplicitný popis len raz
    r2 = t.run_feed("x", cfg, {}, Fake(), [10000])
    assert r2["translated_now"] == 0  # druhý beh z cache
    rows = (tmp_path / "out" / "x-preklady.csv").read_text().splitlines()
    assert rows[0] == "ID;NAME;SHORT_DESCRIPTION;DESCRIPTION"
    assert rows[2] == "2;SK:Predni kolo;;SK:<p>Popis</p>"
