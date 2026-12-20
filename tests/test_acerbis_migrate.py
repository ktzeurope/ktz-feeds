import xml.etree.ElementTree as ET

from feeds.acerbis_migrate import build, plan_groups

XML = """<SHOP>
<SHOPITEM id="1"><GUID>g1</GUID><CODE>0024498.010</CODE><VISIBILITY>hidden</VISIBILITY><PRICE_VAT>10</PRICE_VAT>
 <STOCK><AMOUNT>0</AMOUNT></STOCK></SHOPITEM>
<SHOPITEM id="2"><GUID>g2</GUID><CODE>0024498.090</CODE><VISIBILITY>visible</VISIBILITY><PRICE_VAT>11</PRICE_VAT>
 <STOCK><AMOUNT>0</AMOUNT></STOCK><PRICELISTS><PRICELIST><TITLE>VOC20</TITLE><PRICE_VAT>9</PRICE_VAT></PRICELIST></PRICELISTS></SHOPITEM>
<SHOPITEM id="3"><GUID>g3</GUID><CODE>0024498.030-OLD</CODE><VISIBILITY>hidden</VISIBILITY><PRICE_VAT>12</PRICE_VAT>
 <STOCK><AMOUNT>2</AMOUNT></STOCK></SHOPITEM>
<SHOPITEM id="4"><GUID>g4</GUID><VARIANTS><VARIANT><CODE>0011111.090</CODE></VARIANT></VARIANTS></SHOPITEM>
<SHOPITEM id="5"><GUID>g5</GUID><CODE>0011111.030</CODE><VISIBILITY>visible</VISIBILITY></SHOPITEM>
<SHOPITEM id="6"><GUID>g6</GUID><CODE>0099999.090</CODE></SHOPITEM>
</SHOP>"""


def test_plan_and_build():
    items = list(ET.fromstring(XML).iter("SHOPITEM"))
    groups, manual = plan_groups(items, {"0024498": "kryty_vidlic", "0011111": "x"})
    assert manual == ["0011111"]                     # už má produkt s variantmi -> ručne
    assert len(groups) == 1
    g = groups[0]
    assert g["main"].get("id") == "2"                # nič skladom (OLD sa za hlavný neberie) -> viditeľný
    a, b, plan = build(groups, {"010": "oranžová", "090": "čierna", "030": "biela"})
    assert "<GUID>g1</GUID><CODE>0024498.010-OLD</CODE><VISIBILITY>hidden</VISIBILITY>" in a
    assert "<CODE>0024498.030-OLD</CODE>" in a and "-OLD-OLD" not in a and "<STOCK>" not in a
    assert b.count("<VARIANT>") == 3 and "<GUID>g2</GUID>" in b
    assert "<CODE>0024498.030</CODE>" in b and "<AMOUNT>2</AMOUNT>" in b    # údaje aj z produktu -OLD
    assert "<TITLE>VOC20</TITLE>" in b and "<VALUE>čierna</VALUE>" in b
    assert plan[0]["old"] == [{"id": "1", "code": "0024498.010"}, {"id": "3", "code": "0024498.030"}]
