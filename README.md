# ktz-feeds

Produktové feedy KTZ Europe bez Mergada (Mergado ukončené k 31. 12. 2026).
Beží zadarmo na GitHub Actions každé 2 hodiny, výstupy sú na GitHub Pages (`https://ktzeurope.github.io/ktz-feeds/…`).

| Feed | Skript | Kto ho číta |
|---|---|---|
| `tomanon.xml` | `feeds/tomanon.py` | Shoptet fullgas.shop |
| `ycf.xml`, `ycf-zaruka.xml` | `feeds/ycf.py`, `feeds/ycf_zaruka.py` | Shoptet fullgas.shop |
| `acerbis.xml` | `feeds/acerbis.py` | Shoptet fullgas.shop |
| `gramino-*.xml` | `feeds/gramino.py` | Shoptet (dostupnosti DexShell) |
| `google.xml` | `feeds/google.py` | Google Merchant Center a Facebook katalóg fullgas.shop |
| `nepremokave-web.json` | `pi/web.py` v `ktz-shoptet-export` (Raspberry Pi, každé 3 h) | AI chat Nela (`fullgas-agent`), verejné feedy a stránky nepremokave.sk |

Facebook katalóg nepremokave.sk číta priamo Facebook export Shoptetu, bez tohto repa.

## Poistky
- Preklady CS → SK robí Google Cloud Translation (`GOOGLE_TRANSLATE_KEY`), len nové alebo zmenené texty. Limit na beh aj mesiac je v `config.yaml`, spotreba v `cache/_usage.json`.
- Preklad sa dá opraviť ručne v `cache/<feed>.json`.
- Feed s podozrivo málo položkami sa nezverejní, ostane posledná dobrá verzia a beh skončí chybou (GitHub pošle mail).
- `feeds/translate.py`, `*_compare.py` a `ycf_mergado.py` sú zvyšky po prechode z Mergada. Z `translate.py` sa používa len prekladač a limity.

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
