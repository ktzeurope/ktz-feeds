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


def run(tmp_path, monkeypatch, shop):
    monkeypatch.setattr(a, "OUT_DIR", tmp_path)
    b = a.Budget(1000, 1000, tmp_path / "_u.json")
    r = a.run_category("t", CAT, {"0000001": P}, shop, Fake(), b, {})
    a.write_feed(r.pop("_items"))
    return r, (tmp_path / "acerbis.xml").read_text("utf-8")


def test_new_product_without_price(tmp_path, monkeypatch):
    r, xml = run(tmp_path, monkeypatch, {})
    assert r["new"] == 1 and "<GUID>" not in xml
    assert "Kryt pod motor Acerbis Honda CRF 300 L 2021–2022" in xml
    assert "<PRICE_VAT></PRICE_VAT>" in xml and "<STOCK>" not in xml
    assert "<VALUE>HONDA CRF 300 L</VALUE>" in xml and "<VALUE>2021</VALUE>" in xml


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
                       shop_std={"0000001.090": 79.95, "0000001.110": 0.0}, prices=a.parse_web_prices(WEB))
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
