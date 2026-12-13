import feeds.translate as t


class Fake:
    calls = []

    def translate(self, texts, fmt="html"):
        Fake.calls.append(list(texts))
        return ["SK:" + x for x in texts]


PRODUCTS = [
    {"input": {"CODE": "A1", "NAME": "Zadni kolo", "DESCRIPTION": "Popis"},
     "output": {"CODE": "A1", "NAME": "Zadné koleso červená", "DESCRIPTION": "Popis SK od Mergada"}},
    {"input": {"CODE": "A1-red", "NAME": "Zadni kolo", "DESCRIPTION": "Popis"},
     "output": {"CODE": "A1-red", "NAME": "Zadné koleso", "DESCRIPTION": "Popis SK od Mergada"}},
    {"input": {"CODE": "B2", "NAME": "Novy produkt", "DESCRIPTION": ""}, "output": {"CODE": "B2"}},
]
CFG = {"translate_fields": ["NAME", "DESCRIPTION"], "seed_fields": ["DESCRIPTION"], "min_items": 3}


def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(t, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(t, "OUT_DIR", tmp_path / "out")
    Fake.calls = []


def test_seed_and_translate_only_new(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    b = t.Budget(1000, 1000, tmp_path / "_usage.json")
    r = t.run_feed("x", CFG, PRODUCTS, Fake(), b)
    assert r["seeded"] == 1                      # popis prevzatý z Mergada, Google sa nevolal
    assert sorted(sum(Fake.calls, [])) == ["Novy produkt", "Zadni kolo"]   # len názvy, každý raz
    rows = (tmp_path / "out" / "x-preklady.csv").read_text().splitlines()
    assert rows[0] == "CODE;NAME;DESCRIPTION"
    assert rows[1] == "A1;SK:Zadni kolo;Popis SK od Mergada"
    assert rows[3] == "B2;SK:Novy produkt;"
    # druhý beh: nič nové
    r2 = t.run_feed("x", CFG, PRODUCTS, Fake(), t.Budget(1000, 1000, tmp_path / "_usage.json"))
    assert r2["translated_now"] == 0 and len(Fake.calls) == 1


def test_month_limit(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    (tmp_path / "_usage.json").write_text('{"%s": 995}' % t.dt.date.today().strftime("%Y-%m"))
    b = t.Budget(1000, 1000, tmp_path / "_usage.json")
    r = t.run_feed("x", CFG, PRODUCTS, Fake(), b)
    assert r["translated_now"] == 0 and r["waiting"] == 2   # limit vyčerpaný -> nič sa neplatí


def test_seed_map_and_id_field(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    prods = [{"input": {"ITEM_ID": "15802", "PRODUCTNAME": "Motor", "DESCRIPTION": "Popis CZ"},
              "output": {"NAME": "Motor SK", "DESCRIPTION": "<p>Popis SK</p>"}}]
    cfg = {"translate_fields": ["PRODUCTNAME", "DESCRIPTION"], "id_field": "ITEM_ID",
           "seed_fields": {"PRODUCTNAME": "NAME", "DESCRIPTION": "DESCRIPTION"}, "min_items": 1}
    r = t.run_feed("tm", cfg, prods, Fake(), t.Budget(1000, 1000, tmp_path / "_usage.json"))
    assert r["seeded"] == 2 and r["translated_now"] == 0
    rows = (tmp_path / "out" / "tm-preklady.csv").read_text().splitlines()
    assert rows == ["ITEM_ID;PRODUCTNAME;DESCRIPTION", "15802;Motor SK;<p>Popis SK</p>"]


def test_plain_names_unescaped(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    (tmp_path / "x.json").write_text('{"%s": "Koleso 1.4x10&quot; YCF"}' % t.h('Kolo 1.4x10" YCF'))
    prods = [{"input": {"CODE": "K1", "NAME": 'Kolo 1.4x10" YCF'}, "output": {}}]
    cfg = {"translate_fields": ["NAME"], "text_fields": ["NAME"], "min_items": 1}
    t.run_feed("x", cfg, prods, Fake(), t.Budget(0, 0, tmp_path / "_usage.json"))
    rows = (tmp_path / "out" / "x-preklady.csv").read_text().splitlines()
    assert rows[1] == 'K1;"Koleso 1.4x10"" YCF"'
