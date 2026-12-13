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
