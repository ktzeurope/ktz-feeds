from datetime import date

import feeds.acerbis_reports as r

ACFG = {"availability_on_request": "Na dotaz", "availability_supplier_stock": "Dostupnosť 5-7 dní"}


def test_weekly_lists_events_watch_and_errors():
    st = {"log": [{"date": "2026-12-01", "event": "nový produkt", "code": "OLD"},
                  {"date": "2026-12-20", "event": "nový produkt", "code": "0000001.090"},
                  {"date": "2026-12-21", "event": "naskladnené u dodávateľa", "code": "0000002.090"}],
          "watch": {"0000001.090": {"since": "2026-12-20"}}}
    rep = [{"category": "kryty", "waiting_price": ["0000009"], "waiting_price_variants": []},
           {"supplier_stock": {"error": "timeout"}}]
    md = r.weekly(st, rep, date(2026, 12, 22))
    assert "OLD" not in md and "**nový produkt** (1): `0000001.090`" in md
    assert "`0000001.090` od 2026-12-20" in md and "`0000009`" in md and "acerbis4you.com: timeout" in md


EXPORT = """<SHOP>
<SHOPITEM><NAME>Kryt A</NAME><VISIBILITY>visible</VISIBILITY><AVAILABILITY_OUT_OF_STOCK>Dostupnosť 5-7 dní</AVAILABILITY_OUT_OF_STOCK>
<VARIANTS><VARIANT><CODE>0000001.090</CODE></VARIANT>
<VARIANT><CODE>0000001.110</CODE><AVAILABILITY_OUT_OF_STOCK>Na dotaz</AVAILABILITY_OUT_OF_STOCK></VARIANT></VARIANTS></SHOPITEM>
<SHOPITEM><NAME>Stary</NAME><CODE>0000005.090</CODE><AVAILABILITY_OUT_OF_STOCK>Dostupnosť 5-7 dní</AVAILABILITY_OUT_OF_STOCK></SHOPITEM>
<SHOPITEM><NAME>Ine</NAME><CODE>AC-123</CODE></SHOPITEM>
</SHOP>""".encode()


def test_quarterly_classify_and_proposal():
    shop = r.shop_acerbis(EXPORT)
    assert shop["0000001.090"]["availability"] == "Dostupnosť 5-7 dní"     # z produktu
    res = r.classify(shop, {"0000001.090"}, {"0000001": "89.95"}, ACFG)
    assert res["supplier_stock"] == ["0000001.090"] and res["on_request"] == ["0000001.110"]
    assert res["not_found"] == ["0000005.090"] and res["other_code"] == ["AC-123"]
    assert list(res["proposal"]) == ["0000005.090"] and res["proposal"]["0000005.090"]["to"] == "Na dotaz"
    md = r.quarterly_md(res, len(shop), date(2026, 12, 22))
    assert "| Skladom u dodávateľa (acerbis4you.com) | 1 |" in md and "`0000005.090` Stary" in md
