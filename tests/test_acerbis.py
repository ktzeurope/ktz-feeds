import feeds.acerbis as a

P = {"Code": "0000001", "ProductName_EN": "SKID PLATE FOR HONDA",
     "Description_EN": "<ul><li>Mounting kit included</li></ul>", "Materials_EN": "",
     "Applications": [{"Brand": "HONDA", "Models": [{"Name": "CRF 300 L", "Years": ["2021", "2022"]}]}],
     "Colors": [{"ColorCode": "090", "ColorDescription_EN": "090 - black"},
                {"ColorCode": "110", "ColorDescription_EN": "110 - red"}],
     "Images": [{"ColorCode": "090", "ImageUrl": "http://x/1.jpg", "HiddenInWeb": 0, "OrderNumber": 1}],
     "Attachments": []}
CAT = {"shoptet_category_id": 1, "category_text": "A > B >> C", "default_category": "A > B > C",
       "product_noun": "Kryt pod motor", "short_intro": "Kryt.", "availability": "5-7 dní", "min_items": 1}


class Fake:
    def translate(self, texts, fmt="text"):
        return ["Montážna sada je súčasťou balenia" for _ in texts]


ACFG = {"availability_on_request": "Na dotaz", "availability_supplier_stock": "Dostupnosť 5-7 dní"}


def run(tmp_path, monkeypatch, shop, prices=None, state=None, stock=None):
    monkeypatch.setattr(a, "OUT_DIR", tmp_path)
    b = a.Budget(1000, 1000, tmp_path / "_u.json")
    r = a.run_category("t", CAT, {"0000001": P}, shop, Fake(), b, {}, prices=prices,
                       state=state if state is not None else {}, acfg=ACFG, today="2026-12-21", stock=stock)
    a.write_feed(r.pop("_items"))
    return r, (tmp_path / "acerbis.xml").read_text("utf-8")


def test_new_product_without_price_is_not_sent(tmp_path, monkeypatch):
    st = {}
    r, xml = run(tmp_path, monkeypatch, {}, state=st)
    assert r["new"] == 0 and r["in_feed"] == 0 and "<SHOPITEM>" not in xml
    assert r["waiting_price"] == ["0000001"] and not st["watch"]


def test_new_product_with_price_is_visible_and_watched(tmp_path, monkeypatch):
    st = {}
    r, xml = run(tmp_path, monkeypatch, {}, prices={"0000001.090": "89.95"}, state=st, stock=set())
    assert r["new"] == 1 and "<GUID>" not in xml and "<VISIBILITY>visible</VISIBILITY>" in xml
    assert "Kryt pod motor Acerbis Honda CRF 300 L 2021–2022" in xml
    assert "<PRICE_VAT>89.95</PRICE_VAT><STANDARD_PRICE>89.95</STANDARD_PRICE>" in xml
    assert "<AVAILABILITY_OUT_OF_STOCK>Na dotaz</AVAILABILITY_OUT_OF_STOCK>" in xml
    assert "0000001.110" not in xml                 # červená nemá cenu na acerbis.com -> zatiaľ nie
    assert r["waiting_price_variants"] == ["0000001.110"] and "<STOCK>" not in xml
    assert "<VALUE>HONDA CRF 300 L</VALUE>" in xml and "<VALUE>2021</VALUE>" in xml
    assert list(st["watch"]) == ["0000001.090"] and st["availability"]["0000001.090"] == "Na dotaz"
    assert st["log"][-1]["event"] == "nový produkt"


def test_new_product_already_in_supplier_stock(tmp_path, monkeypatch):
    st = {}
    r, xml = run(tmp_path, monkeypatch, {}, prices={"0000001.090": "89.95"}, state=st, stock={"0000001.090"})
    assert "<AVAILABILITY_OUT_OF_STOCK>Dostupnosť 5-7 dní</AVAILABILITY_OUT_OF_STOCK>" in xml
    assert not st["watch"] and st["availability"]["0000001.090"] == "Dostupnosť 5-7 dní"


def test_existing_product_new_color_only_with_price(tmp_path, monkeypatch):
    st = {}
    shop = {"0000001.090": ("G1", True)}
    r, xml = run(tmp_path, monkeypatch, shop, state=st)
    assert "<GUID>G1</GUID>" in xml and "0000001.110" not in xml and "<VISIBILITY>" not in xml
    assert "<PRICE_VAT></PRICE_VAT>" in xml and "AVAILABILITY_OUT_OF_STOCK" not in xml   # existujúca farba sa nemení
    r, xml = run(tmp_path, monkeypatch, shop, prices={"0000001.110": "99.95"}, state=st, stock=set())
    assert "<CODE>0000001.110</CODE>" in xml and "<PRICE_VAT>99.95</PRICE_VAT>" in xml
    assert xml.count("AVAILABILITY_OUT_OF_STOCK>Na dotaz") == 1 and st["log"][-1]["event"] == "nová farba"


def test_watch_until_first_supplier_stock():
    st = {"watch": {"0000001.090": {"since": "2026-12-01", "product": "0000001"}, "0000002.090": {}},
          "availability": {}}
    res = a.update_watch(st, {"0000001.090"}, ACFG, "2026-12-21")
    assert res["now_in_stock"] == ["0000001.090"] and list(st["watch"]) == ["0000002.090"]
    assert st["availability"] == {"0000001.090": "Dostupnosť 5-7 dní", "0000002.090": "Na dotaz"}
    # dodávateľ nedostupný -> nič sa nemení
    before = repr(st)
    a.update_watch(st, None, ACFG, "2026-12-22")
    assert repr(st) == before


class FakeResp:
    def __init__(self, items):
        self.items = items

    def raise_for_status(self):
        pass

    def json(self):
        return {"data": {"products": {"items": [{"sku": s} for s in self.items]}}}


class FakeSession:
    def __init__(self, have):
        self.have, self.calls, self.headers = have, [], {}

    def post(self, url, json, timeout):
        import re
        self.calls.append(json["query"])
        asked = re.findall(r'"AC ([^"]+)"', json["query"])
        return FakeResp([f"AC {c}" for c in asked if c in self.have] + ["CY 0028030.090"])


def test_a4y_in_stock_batches():
    s = FakeSession({"0000001.090", "0000003.110"})
    codes = [f"000000{i}.090" for i in range(1, 8)] + ["0000003.110"]
    got = a.a4y_in_stock(codes, batch=3, pause=0, session=s)
    assert got == {"0000001.090", "0000003.110"} and len(s.calls) == 3
    assert 'sku:{in:["AC 0000001.090"' in s.calls[0]


def test_variant_price_fallback():
    assert a.variant_price("1.090", "1", {"1": "10.00"}) == "10.00"           # web nemá ceny po farbách
    assert a.variant_price("1.110", "1", {"1": "10.00", "1.090": "10.00"}) == "10.00"   # farba bez ceny = cena inej farby
    assert a.variant_price("2.110", "2", {"1": "10.00"}) is None


def test_existing_variants_get_guid(tmp_path, monkeypatch):
    r, xml = run(tmp_path, monkeypatch, {"0000001.090": ("G1", True), "0000001.110": ("G1", True)})
    assert r["updated"] == 1 and "<GUID>G1</GUID>" in xml


def test_not_migrated_is_skipped(tmp_path, monkeypatch):
    r, xml = run(tmp_path, monkeypatch, {"0000001.090": ("G1", True), "0000001.110": ("G2", False)})
    assert r["skipped_not_migrated"] == ["0000001"] and r["in_feed"] == 0


def test_hidden_images_used_only_as_fallback_for_variant():
    p = dict(P, Images=[
        {"ColorCode": "110", "ImageUrl": "http://x/red.jpg", "HiddenInWeb": 0, "OrderNumber": 1},
        {"ColorCode": "110", "ImageUrl": "http://x/red-hidden.jpg", "HiddenInWeb": 1, "OrderNumber": 2},
        {"ColorCode": "090", "ImageUrl": "http://x/black-a.jpg", "HiddenInWeb": 1, "OrderNumber": 1},
        {"ColorCode": "090", "ImageUrl": "http://x/black-b.jpg", "HiddenInWeb": 1, "OrderNumber": 2}])
    it = a.build_item("0000001", p, {a.h("Mounting kit included"): "Montážna sada"}, CAT)
    assert dict((c, img) for c, _, img in it["variants"]) == {"0000001.090": "http://x/black-a.jpg",
                                                             "0000001.110": "http://x/red.jpg"}
    # čierna vpredu aj so skrytými fotkami; skrytá fotka inej farby sa nepoužije
    assert it["images"] == ["http://x/black-a.jpg", "http://x/black-b.jpg", "http://x/red.jpg"]


EXPORT = ('<SHOP><SHOPITEM><CODE>X</CODE><CATEGORIES><CATEGORY id="1">A &gt;&gt; B &gt;&gt; C</CATEGORY>'
          '<DEFAULT_CATEGORY id="1">A &gt; B &gt; C</DEFAULT_CATEGORY></CATEGORIES></SHOPITEM></SHOP>').encode()


def test_category_name_matches():
    a.check_category("t", CAT, a.shop_category_paths(EXPORT))


def test_category_renamed_in_shoptet_stops():
    import pytest
    renamed = EXPORT.replace(b"B &gt; C</DEFAULT", b"B &gt; C nove</DEFAULT")
    with pytest.raises(a.CategoryMismatch):
        a.check_category("t", CAT, a.shop_category_paths(renamed))


def test_category_not_in_export_stops_unless_skipped():
    import pytest
    with pytest.raises(a.CategoryMismatch):
        a.check_category("t", CAT, {})
    a.check_category("t", {**CAT, "skip_category_check": True}, {})


def test_black_combo_images_first(tmp_path, monkeypatch):
    p = {**P, "Colors": [{"ColorCode": "010", "ColorDescription_EN": "010 - orange"},
                         {"ColorCode": "313", "ColorDescription_EN": "313 - black/oran."}],
         "Images": [{"ColorCode": "010", "ImageUrl": "http://x/or.jpg", "HiddenInWeb": 0, "OrderNumber": 1},
                    {"ColorCode": "313", "ImageUrl": "http://x/bo.jpg", "HiddenInWeb": 0, "OrderNumber": 1}]}
    it = a.build_item("0000001", p, {a.h(t): "x" for t in a.paragraphs_en(p["Description_EN"])}, CAT)
    assert it["images"][0] == "http://x/bo.jpg"
    assert it["variants"][0][1] == "čierna/oranžová"


WEB = '''<div class="card card-product"><a class="js-card-product" href="/row/x/skid-plates/0000001">
<span class="price-now">89,95 €</span></a><ul>
<li><button class="btn button-thumb-color" content-image="https://x/colors/color-090.svg" product-price="89.9500"></button></li>
<li><button class="btn button-thumb-color" content-image="https://x/colors/color-110.svg" product-price="99.9500"></button></li>
</ul></div>'''


def test_parse_web_prices_per_color():
    p = a.parse_web_prices(WEB)
    assert p == {"0000001.090": "89.95", "0000001": "89.95", "0000001.110": "99.95"}


def test_std_price_only_where_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(a, "OUT_DIR", tmp_path)
    b = a.Budget(1000, 1000, tmp_path / "_u.json")
    shop = {"0000001.090": ("G1", True), "0000001.110": ("G1", True)}
    r = a.run_category("t", CAT, {"0000001": P}, shop, Fake(), b, {},
                       shop_std={"0000001.090": 79.95, "0000001.110": 0.0}, prices=a.parse_web_prices(WEB), acfg=ACFG)
    xml = "".join(r["_items"])
    assert r["std_price_filled"] == ["0000001.110"]
    assert "<STANDARD_PRICE>99.95</STANDARD_PRICE>" in xml and "79.95" not in xml and xml.count("<STANDARD_PRICE>") == 1


def test_web_prices_refresh_weekly(monkeypatch):
    calls = []
    monkeypatch.setattr(a, "fetch_web_prices", lambda path: calls.append(path) or {"0000001": "89.95"})
    store = {}
    cat = {"web_listing": "row/x"}
    assert a.web_prices("t", cat, store, 7, "2026-12-19") is None and len(calls) == 1
    a.web_prices("t", cat, store, 7, "2026-12-23")
    assert len(calls) == 1                          # menej ako 7 dní -> web sa nečíta
    a.web_prices("t", cat, store, 7, "2026-12-26")
    assert len(calls) == 2 and store["prices"]["0000001"] == "89.95"


def test_main_end_to_end(tmp_path, monkeypatch):
    import json
    import shutil
    root = tmp_path / "repo"
    (root / "cache").mkdir(parents=True)
    shutil.copy(a.ROOT / "config.yaml", root / "config.yaml")
    monkeypatch.setattr(a, "ROOT", root)
    monkeypatch.setattr(a, "CACHE_DIR", root / "cache")
    monkeypatch.setattr(a, "OUT_DIR", root / "public")
    monkeypatch.setenv("SHOPTET_EXPORT_URL", "https://x/export")
    monkeypatch.delenv("GOOGLE_TRANSLATE_KEY", raising=False)
    cat = a.yaml.safe_load((root / "config.yaml").read_text("utf-8"))["acerbis"]["categories"]["kryty"]
    shop_cats = {str(cat["shoptet_category_id"]): {a.cat_path(cat["default_category"])}}
    monkeypatch.setattr(a, "fetch_shop", lambda url, m: ({"0000002.090": ("G2", True)}, shop_cats, {}))
    monkeypatch.setattr(a, "web_prices", lambda *x: None)
    p2 = {**P, "Code": "0000002"}
    monkeypatch.setattr(a, "fetch_acerbis", lambda *x: {"0000001": P, "0000002": p2})
    asked = []
    monkeypatch.setattr(a, "a4y_stock", lambda codes: asked.extend(codes) or {})
    (root / "cache" / "acerbis_prices.json").write_text(json.dumps({"prices": {"0000001.090": "89.95"}}))
    (root / "cache" / "acerbis.json").write_text(json.dumps({a.h("Mounting kit included"): "Montážna sada"}))
    cat_min = dict(cat, min_items=1)
    conf = a.yaml.safe_load((root / "config.yaml").read_text("utf-8"))
    conf["acerbis"]["categories"] = {"kryty": cat_min}     # ostatné kategórie nie sú v exporte testu
    (root / "config.yaml").write_text(a.yaml.safe_dump(conf, allow_unicode=True), "utf-8")
    assert a.main() == 0
    xml = (root / "public" / "acerbis.xml").read_text("utf-8")
    st = json.loads((root / "cache" / "acerbis_state.json").read_text("utf-8"))
    assert asked == ["0000001.090", "0000001.110", "0000002.090", "0000002.110"]   # všetky farby (aj porovnanie cien)
    assert xml.count("<SHOPITEM>") == 2 and "<GUID>G2</GUID>" in xml
    assert list(st["watch"]) == ["0000001.090"]
    rep = json.loads((root / "public" / "acerbis-report.json").read_text("utf-8"))
    assert rep[-2]["supplier_stock"]["watching"] == ["0000001.090"]


def test_capacity_and_tank_color_codes():
    assert a.capacity("FUEL TANK FOR HONDA CRF 250 L-M 12,5L") == "12,5 l"
    assert a.capacity("FUEL TANK FOR KTM 17L") == "17 l"
    assert a.capacity("FUEL TANKS FOR YAMAHA 5L") == "5 l"
    assert a.capacity("FUEL TANK FOR SUZUKI") == ""
    assert a.color_sk({"ColorDescription_EN": "090.700 - Black 700"}) == "čierna"
    assert a.color_sk({"ColorDescription_EN": "120.700 - Natural 700"}) == "priesvitná"
    html = ('<div class="card-product"><a class="js-card-product" href="/x/0026306"></a>'
            '<button class="button-thumb-color" content-image="https://m/colors/color-090.700.svg" product-price="369.95"></button>'
            '<button class="button-thumb-color" content-image="https://m/colors/color-120.700.svg" product-price="379.95"></button></div>')
    pr = a.parse_web_prices(html)
    assert pr["0026306.090.700"] == "369.95" and pr["0026306.120.700"] == "379.95"


def test_tank_name_with_capacity():
    p = {**P, "ProductName_EN": "FUEL TANK FOR KTM 12L"}
    it = a.build_item("0000001", p, {a.h(x): x for x in a.paragraphs_en(p.get("Description_EN"))},
                      {"product_noun": "Palivová nádrž", "short_intro": "x", "name_capacity": True})
    assert it["name"].startswith("Palivová nádrž Acerbis") and "– 12 l" in it["name"]


def test_fetch_acerbis_subcategory_filter(monkeypatch):
    class R:
        def __init__(s, text="", j=None): s.text, s._j = text, j
        def raise_for_status(s): pass
        def json(s): return s._j
    j = {"Categories": [{"SubCategories": [
        {"Description_EN": "KTM", "Products": [{"Code": "0000001"}]},
        {"Description_EN": "Gas Caps", "Products": [{"Code": "0000009"}]}]}]}
    class S:
        headers = {}
        def get(s, url, **k):
            return R('format=CSV&token=' + "a" * 30) if "/json/" not in url else R(j=j)
    monkeypatch.setattr(a.requests, "Session", S)
    assert list(a.fetch_acerbis(28, "28", "", ["KTM"])) == ["0000001"]
    assert sorted(a.fetch_acerbis(28, "28")) == ["0000001", "0000009"]


# ---------------------------------------------------------------- viac zdrojov, pravidlá názvov (21. 12. 2026)
def test_fetch_sources_merges_pages_and_filters():
    from feeds.acerbis import fetch_sources
    calls = []

    def fake(category, page, token, subcats):
        calls.append((category, page, tuple(subcats or ())))
        return {f"00{category}": {"Code": f"00{category}", "ProductName_EN": "FULL KIT"},
                "0000001": {"Code": "0000001", "ProductName_EN": "SHOULDER PROTECTORS"}}
    cat = {"sources": [{"category": 21, "page": "21-honda", "subcategories": ["Full Plastic Kits"]},
                       {"category": 27, "page": "27-ktm", "subcategories": ["Full Plastic Kits"]}],
           "exclude_name": "SHOULDER"}
    prods = fetch_sources(cat, "", fake)
    assert calls == [(21, "21-honda", ("Full Plastic Kits",)), (27, "27-ktm", ("Full Plastic Kits",))]
    assert sorted(prods) == ["0021", "0027"]


def test_fetch_sources_legacy():
    from feeds.acerbis import acerbis_sources
    assert acerbis_sources({"acerbis_category": 28, "acerbis_page": "28-tanks", "acerbis_subcategories": ["KTM"]}) == \
        [{"category": 28, "page": "28-tanks", "subcategories": ["KTM"]}]
    assert acerbis_sources({"acerbis_category": 10029}) == [{"category": 10029, "page": 10029, "subcategories": None}]


def test_product_noun_rules():
    from feeds.acerbis import product_noun
    cat = {"product_noun": "Chrániče rúk", "short_intro": "Chrániče rúk Acerbis.",
           "noun_rules": [["mounting", "Montážna sada chráničov rúk", "Montážna sada Acerbis."], ["replacement", "Náhradný diel chráničov rúk"]]}
    assert product_noun({"ProductName_EN": "MOUNTING KIT X-FACTORY"}, cat) == ("Montážna sada chráničov rúk", "Montážna sada Acerbis.")
    assert product_noun({"ProductName_EN": "REPLACEMENT PLASTIC"}, cat) == ("Náhradný diel chráničov rúk", "Chrániče rúk Acerbis.")
    assert product_noun({"ProductName_EN": "X-FACTORY HANDGUARDS"}, cat) == ("Chrániče rúk", "Chrániče rúk Acerbis.")


def test_web_prices_multiple_paths(monkeypatch):
    import feeds.acerbis as a
    seen = []
    monkeypatch.setattr(a, "fetch_web_prices", lambda p: seen.append(p) or {p: "1.00"})
    store = {}
    assert a.web_prices("x", {"web_listing": ["a", "b"]}, store, 1, "2026-12-21") is None
    assert seen == ["a", "b"] and store["prices"] == {"a": "1.00", "b": "1.00"}


def test_color_sk_words_and_years():
    from feeds.acerbis import color_sk
    c = lambda d: color_sk({"ColorDescription_EN": d})
    assert c("090 - Black") == "čierna"                    # COLOR_SK má prednosť
    assert c("011.016 - Orange 016") == "oranžová KTM"
    assert c("553.024 - model year 24") == "farby 2024"
    assert c("553.009 - model year 009") == "farby 2009"
    assert c("553.098 - replica 98") == "replika 1998"
    assert c("553.304 - replica 304") == "replika 304"
    assert c("313 - black/oran.") == "čierna/oranžová"
    assert c("442 - orange fluo / black") == "oranžová fluo/čierna"
    assert c("279 - yellow//black") == "žltá/čierna"
    assert c("553 - standard") == "štandardná"


def test_duplicate_color_names_get_code():
    from feeds.acerbis import build_item, color_sk
    assert color_sk({"ColorDescription_EN": "000 - Master configuratore"}) == "štandardná"
    p = {"Code": "0022397", "ProductName_EN": "X", "Description_EN": "", "Applications": [],
         "Colors": [{"ColorCode": "325", "ColorDescription_EN": "325 - black/green"},
                    {"ColorCode": "719", "ColorDescription_EN": "719 - black/green"},
                    {"ColorCode": "090", "ColorDescription_EN": "090 - black"}], "Images": []}
    cat = {"product_noun": "Chrániče rúk", "short_intro": "x"}
    names = {v: n for v, n, _ in build_item("0022397", p, {}, cat)["variants"]}
    assert names == {"0022397.090": "čierna", "0022397.325": "čierna/zelená (325)", "0022397.719": "čierna/zelená (719)"}


def test_universal_name():
    from feeds.acerbis import build_item, model_name
    assert model_name("MX UNIKO VENTED HANDGUARDS") == "MX Uniko Vented"
    assert model_name("X-FACTORY HANDGUARDS FOR KTM") == "X-Factory"
    assert model_name("TEKETMAGNET SWINGARM PROTECTION K-H-G") == "Teketmagnet K-H-G"
    assert model_name("X-BRAKE 2.0 DISC COVER") == "X-Brake 2.0"
    assert model_name("ACERBIS CHAIN GUIDE") == ""
    assert model_name("MOUNTING ARGON STANDARD") == "Argon Standard"
    brands = ["KTM", "HONDA", "YAMAHA", "KAWASAKI", "SUZUKI"]
    p = {"Code": "0009846", "ProductName_EN": "MX UNIKO VENTED HANDGUARDS", "Description_EN": "", "Images": [],
         "Colors": [{"ColorCode": "090", "ColorDescription_EN": "090 - black"}],
         "Applications": [{"Brand": b, "Models": [{"Name": "X", "Years": [2020]}]} for b in brands]}
    it = build_item("0009846", p, {}, {"product_noun": "Chrániče rúk", "short_intro": "x"})
    assert it["name"] == "Chrániče rúk Acerbis MX Uniko Vented – univerzálne"
    assert it["params"]["Motocykel"] == brands          # kompatibilita ostáva v parametroch


def test_source_params_typ():
    srcs = {"sources": [{"category": 1, "page": "1-a", "params": {"Typ": "Montážne sady"}},
                        {"category": 2, "page": "2-b", "params": {"Typ": "Otvorené (motocross)"}}],
            "product_noun": "Chrániče rúk", "short_intro": "x"}
    data = {1: {"0000001": {**P, "Code": "0000001"}}, 2: {"0000001": {**P, "Code": "0000001"}, "0000002": {**P, "Code": "0000002"}}}
    prods = a.fetch_sources(srcs, fetch=lambda c, page, tok, sub: data[c])
    assert prods["0000001"]["_params"] == {"Typ": "Montážne sady"}           # prvý zdroj vyhrá
    assert prods["0000002"]["_params"] == {"Typ": "Otvorené (motocross)"}
    it = a.build_item("0000002", prods["0000002"], {a.h(x): x for x in a.paragraphs_en(P.get("Description_EN"))}, srcs)
    assert it["params"]["Typ"] == ["Otvorené (motocross)"]


def test_update_prices_existing_variant():
    p = {**P}
    cache = {a.h(x): x for x in a.paragraphs_en(p.get("Description_EN"))}
    shop = {"0000001.090": ("G1", True), "0000001.110": ("G1", True)}
    a.SHOP_INFO.clear(); a.SHOP_INFO.update({"0000001.090": ("Kryt", 80.0), "0000001.110": ("Kryt", 89.95)})
    web = {"0000001.090": "89.95", "0000001": "89.95"}
    acfg = {"availability_on_request": "x", "availability_supplier_stock": "y", "update_prices": True}
    r = a.run_category("t", {"min_items": 1, "product_noun": "Kryt", "short_intro": "x", "shoptet_category_id": 1,
                             "category_text": "A", "default_category": "A"},
                       {"0000001": p}, shop, None, a.Budget(10**6, 10**6, a.Path("/nonexistent/u.json")), cache, {}, web, {}, acfg, "2026-12-22",
                       set(), web)
    xml = r["_items"][0]
    assert "<CODE>0000001.090</CODE>" in xml and xml.count("<PRICE_VAT>89.95</PRICE_VAT>") == 2
    assert r["price_changes"] == [{"code": "0000001.090", "old": 80.0, "new": 89.95}]
    acfg["update_prices"] = False
    r = a.run_category("t", {"min_items": 1, "product_noun": "Kryt", "short_intro": "x", "shoptet_category_id": 1,
                             "category_text": "A", "default_category": "A"},
                       {"0000001": p}, shop, None, a.Budget(10**6, 10**6, a.Path("/nonexistent/u.json")), cache, {}, web, {}, acfg, "2026-12-22",
                       set(), web)
    assert "<PRICE_VAT>89.95</PRICE_VAT>" not in r["_items"][0] and r["price_changes"] == []
