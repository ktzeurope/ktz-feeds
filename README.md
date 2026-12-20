# ktz-feeds

Preklady produktov CS → SK pre Mergado (náhrada doplnku Mergado Translate, 18 €/mes.).
Beží zadarmo na GitHub Actions každé 2 hodiny, výstupy sú na GitHub Pages.

## Ako to funguje
1. Cez **Mergado API** (token len na čítanie) sa načítajú produkty projektov YCF new a Tomanon new – český vstup aj výstup.
2. Hotové preklady z výstupu Mergada sa prevezmú do `cache/` bez volania Googlu (pole `seed_fields`).
3. Cez **Google Cloud Translation** sa prekladajú len nové alebo zmenené texty.
4. Vznikne `ycf-preklady.csv` a `tomanon-preklady.csv`, ktoré Mergado načíta pravidlom „Import dátového súboru“ namiesto Translate.

Výstupy: `https://ktzeurope.github.io/ktz-feeds/ycf-preklady.csv`, `…/tomanon-preklady.csv`, `…/report.json`.

## Secrets
- `MERGADO_TOKEN` – Mergado osobný token, oprávnenia len na čítanie projektov (platný do 12/2027)
- `GOOGLE_TRANSLATE_KEY` – API kľúč Google Cloud Translation

## Poistky
- Limit znakov na beh aj na mesiac (`config.yaml`, mesačne 450 000 – pod bezplatnou hranicou Google). Spotreba je v `cache/_usage.json` a v `report.json`.
- Projekt s menším počtom položiek ako `min_items` sa nezverejní a beh skončí chybou (GitHub pošle mail).
- Preklad sa dá opraviť ručne v `cache/<feed>.json`.

## Acerbis → Shoptet (`feeds/acerbis.py`)
Produkty Acerbis z Marketing Tool (marketing.acerbis.it) priamo do Shoptetu – bez Mergada.

1. Stiahne JSON každej kategórie z `config.yaml` (napr. Skid Plates 10029), farby = varianty jedného produktu.
2. Odseky popisov preloží EN → SK (Google, rovnaké limity; hotové preklady v `cache/acerbis.json`, dajú sa opraviť ručne).
3. Podľa exportu zo Shoptetu zistí stav každého produktu:
   - farby už sú varianty jedného produktu → pošle sa s jeho GUID (aktualizácia textov, fotiek, kompatibility, rokov),
   - kód nie je nikde → nový produkt **len s cenou z www.acerbis.com** (zverejnený; bez ceny sa neposiela),
   - farba je ešte samostatný produkt → **preskočí sa** (inak CODE_CONFLICT), zoznam v `acerbis-report.json`.
4. **Jeden spoločný výstup pre všetky kategórie:** `https://ktzeurope.github.io/ktz-feeds/acerbis.xml` → Shoptet → Automatické importy
   (1× denne, „Nemeniť produkty a varianty, ktoré nie sú obsiahnuté v importovanom súbore“, URL podľa názvu **nemeniť**).

Existujúcim produktom sa nemení cena, sklad, viditeľnosť ani dostupnosť – VOC cenníky a akcie sa robia ručne v Shoptete.
Novinky sa denne kontrolujú na acerbis4you.com (dostupnosť Momentálne nedostupné / 5-7 dní), kým ich dodávateľ prvýkrát nemá.
Týždenný report a štvrťročná kontrola: `feeds/acerbis_reports.py`, podrobnosti v `docs/acerbis-postup.md`.
Kategória s `>>` = produkt len v poslednej kategórii. **Nová kategória Acerbis = nový blok v `config.yaml` → `acerbis.categories`**
(pribudne do toho istého `acerbis.xml`). Pred zaradením kategórie, ktorá už v Shoptete existuje ako samostatné farby, treba
jednorazovú migráciu na varianty (inak sa jej produkty preskočia).

Secrets: `ACERBIS_TOKEN` (token z odkazu Export na marketing.acerbis.it), `SHOPTET_EXPORT_URL`
(productsComplete export fullgas.shop **bez** `manufacturerId` – doplní sa sám). Bez nich sa krok preskočí.
Upozornenia: chyba alebo konflikt → beh skončí červeno a GitHub pošle mail; keď nevyjde žiadna kategória, ostane zverejnená posledná dobrá verzia feedu.
