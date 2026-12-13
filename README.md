# ktz-feeds

Úprava produktových feedov KTZ Europe (fullgas.shop) bez Mergada. Beží zadarmo na GitHub Actions a výstupy sú na GitHub Pages.

## Fázy
1. **Preklady** (namiesto Mergado Translate): `public/<feed>-preklady.csv` → Mergado pravidlo „Import dátového súboru (CSV)“, párovanie podľa ID.
2. **YCF new + Tomanon new** – pravidlá prepísané do Pythonu, výstupný XML pre Shoptet import.
3. **Google Nákupy, DSA, nepremokave FB, gramino, kronium** → zrušenie Mergada.

## Nastavenie (jednorazovo)
1. Settings → Secrets and variables → Actions → New repository secret:
   - `FEED_YCF_URL` – vstupný feed projektu YCF new (Shoptet kompletný)
   - `FEED_TOMANON_URL` – vstupný feed projektu Tomanon new (Heureka CZ)
   - `GOOGLE_TRANSLATE_KEY` – API kľúč Google Cloud Translation (obmedzený len na Translation API)
2. Settings → Pages → Source: **GitHub Actions**.
3. Actions → „Feedy KTZ“ → Run workflow.

Výstupy: `https://ktzeurope.github.io/ktz-feeds/ycf-preklady.csv`, `…/tomanon-preklady.csv`, `…/report.json`.

## Poistky
- Feed s menším počtom položiek ako `min_items` sa nezverejní a beh skončí chybou, o ktorej GitHub pošle mail.
- Prekladá sa len text, ktorý ešte nie je v `cache/`. Limit znakov na jeden beh je v `config.yaml`.
- Preklad sa dá opraviť ručne v `cache/<feed>.json`.
