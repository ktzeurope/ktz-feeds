# Acerbis → fullgas.shop – postup a poznámky

Prvá kategória: **Kryty pod motor** (Acerbis Skid Plates 10029). Ďalšie kategórie Acerbis sa robia rovnako, postup je nižšie.
Posledná aktualizácia: 20. 12. 2026 (doplnený vzor SEO kategórie a podkategórií podľa krytov pod motor)

## Ako to funguje

```
marketing.acerbis.it (JSON export kategórie)
  → feeds/acerbis.py (GitHub Actions)
  → https://ktzeurope.github.io/ktz-feeds/acerbis.xml (+ acerbis-report.json)
  → Shoptet › Produkty › Automatické importy (1× denne)
```

- Jeden produkt Acerbis = jeden produkt v Shoptete, **farby = varianty** (parameter variantu `Farba`, kód variantu `KÓD.FARBA`, napr. `0024291.090`).
- Feed posiela názov, popis (preložený EN → SK), kategóriu, fotky, parametre Motocykel / Model / Rok výroby a varianty s fotkou.
- Dlhá kompatibilita (tabuľka nad 24 000 bajtov, napr. univerzálne chrániče rúk s 500 modelmi) sa píše skrátene – jeden riadok na značku. Shoptet inak nespraví export produktov (popis max. 32 767 bajtov; 26. 12. 2026).
- **Existujúcim produktom nikdy nemení cenu, sklad, viditeľnosť ani dostupnosť** (výnimky nižšie). VOC cenníky a akčné ceny sa robia ručne.
- **Novinky (od 20. 12. 2026):** nový produkt alebo nová farba ide do Shoptetu **len keď má cenu na www.acerbis.com**
  – predajná aj štandardná cena = cena Acerbis, nový produkt hneď `VISIBILITY visible`. Bez ceny sa neposiela vôbec
  (je len v reporte `waiting_price` / týždennom reporte).
- **Dostupnosť noviniek** (dostupnosť pri vypredaní, „Skladom“ rieši Shoptet sám podľa vlastného skladu):
  - acerbis4you.com ju má (aj 1 ks) → `Dostupnosť 5-7 dní`,
  - nemá → `Momentálne nedostupné` (zákazník môže objednať, povieme mu termín a môže počkať; zmena z „Na dotaz“ 20. 12. 2026),
  - novinka sa sleduje **každý deň, kým ju dodávateľ prvýkrát nemá skladom** (môže to trvať mesiace), potom sa prestane
    sledovať a ďalej ju kontroluje len štvrťročná kontrola. Stav v `cache/acerbis_state.json` (`watch`, `availability`, `log`).
- Stav produktu sa zisťuje podľa exportu zo Shoptetu:
  - farby sú už varianty jedného produktu → aktualizácia cez GUID,
  - kód v Shoptete nie je → nový produkt,
  - niektorá farba je ešte samostatný produkt → **preskočí sa** (je v `acerbis-report.json` → `skipped_not_migrated`), najprv treba ručná migrácia na varianty.

## Sklad dodávateľa – acerbis4you.com (Prodeals BVBA)

- Kód sa páruje 1:1: SKU u nich = `AC ` + náš kód variantu (`AC 0024253.313`).
- Číta sa **verejný katalóg (GraphQL) bez prihlásenia** – v katalógu sú len kusy skladom, vypredaný kus z neho zmizne
  (overené 20. 12. 2026 na skid plates: všetkých 170 zobrazených kusov „In stock“, chýbajúce farby nemajú ani stránku).
  Prihlásenie by ukázalo len počet kusov – netreba, heslo sa nikde neukladá.
- 1 požiadavka na 50 kódov, pauza 2 s, len sledované novinky → ich server sa nezaťažuje.
- Keď acerbis4you nie je dostupný, dostupnosti sa v ten deň nemenia (chyba je v reporte).

## Týždenný report a štvrťročná kontrola

- **Týždenný report:** každý pondelok po rannom behu nový issue „Acerbis – týždenný report“ (GitHub pošle mail):
  novinky a naskladnenia za 7 dní, sledované novinky, kódy bez ceny na acerbis.com, chyby. Ručne: Actions › Feedy KTZ ›
  Run workflow › akcia `tyzdenny-report`.
- **Štvrťročná kontrola** (pripomienka 15. 1., 4., 7., 10.): Actions › Feedy KTZ › Run workflow › akcia
  `stvrtrocna-kontrola` → issue „Acerbis – štvrťročná kontrola“ + `acerbis-kontrola.json`. Všetky produkty ACERBIS
  z exportu Shoptetu (všetky kategórie) porovná s acerbis4you: skladom → 5-7 dní, nie je u dodávateľa a Acerbis ho
  predáva → Momentálne nedostupné, nie je nikde → kandidát na zmazanie + 301 (skill zmaz-produkt-fullgas). **Nič nemení** – po
  schválení sa kódy zapíšu do `cache/acerbis_state.json` → `availability` a denný feed ich pošle.

## Kedy beží

| Čo | Kedy |
|---|---|
| Acerbis feed | 1× denne o 02:17 UTC (03:17 SK v zime); pri meškaní GitHubu do 03:59 UTC (zmenené 22. 12. 2026 – 22. 12. GitHub spustil beh o 04:17 UTC až o 05:08 UTC, po importe Shoptetu) |
| Acerbis feed hneď | po každom push do `config.yaml`, `feeds/**`, `.github/workflows/**` a pri ručnom spustení (Actions › Feedy KTZ › Run workflow) |
| Preklady pre Mergado (YCF, Tomanon) | každé 2 hodiny, ten istý workflow |
| Import do Shoptetu | automatický import #82 úplný 1× denne o **05:30 SK** (overené v histórii importov 22. 12. 2026); feed musí byť hotový skôr |

**Export Shoptetu sa sťahuje max. 1× denne (od 22. 12. 2026):** prvý beh dňa (UTC) ho stiahne do `shoptet-export.xml`
(actions/cache, kľúč = dátum), ďalšie behy v ten deň (push, ručné spustenie, kontrola, migrácia) použijú ten istý súbor cez
`feeds/shop_cache.py`. Dôvod: pri častom sťahovaní Shoptet vracia 403 a treba generovať nový hash. Dôsledok: zmeny v Shoptete
z toho dňa feed uvidí až na druhý deň. Ručne export Shoptetu (prehliadač, skripty) sťahovať čo najmenej.

Keď Acerbis v danom behu nebeží, workflow prevezme posledný zverejnený `acerbis.xml`, aby feed na Pages nezmizol.

## Dlaždice vs. rozbaľovací zoznam variantov (vyriešené 19. 12. 2026)

- Shoptet (Nastavenia › Produkty › Zobrazenie › Varianty tovaru = **jednoduchý náhľad**) ukáže varianty ako **dlaždice s fotkou len vtedy, keď má fotku každý variant**. Ak chýba čo i len jednému, ukáže **select**.
- Nastavenie hodnôt parametra `Farba` (Nastavenia › Produkty › Parametre a príznaky › Parametre variantov › Farba, id=4) s tým **nesúvisí** – hodnoty nemajú obrázok ani farbu.
- Príčina: Acerbis má časť fotiek označenú `HiddenInWeb = 1` (Marketing Tool ich aj tak ukazuje). Feed ich zahadzoval → 34 zo 194 variantov bez fotky → select pri 29 produktoch (napr. Beta 0024291 čierna).
- Oprava (commit `c4d6c04`): variant bez viditeľnej fotky dostane skrytú fotku **svojej** farby, tá sa pridá aj na koniec galérie. Fotku inej farby variant nikdy nedostane (zákazník by objednal zlú farbu).

## Poradie a názvy farieb (19. 12. 2026)

- **Poradie variantov na webe = poradie hodnôt parametra `Farba`** v Shoptete (Parametre variantov › Farba), nie poradie vo feede. `čierna` je presunutá na 1. miesto → kde produkt má čiernu, je prvá (platí pre všetky produkty v e-shope, nielen Acerbis).
- Názvy použitých hodnôt sú zjednotené na **malé písmená** (`červená`, `čierna/oranžová`, `strieborná`…), skratka `KTM` ostáva veľkými (`oranžová KTM`). Feed (`COLOR_SK`) posiela tiež malými – Shoptet páruje hodnoty bez ohľadu na veľkosť písmen.
- Nová farba → do `COLOR_SK` zapísať malými písmenami.

## Kontroly

- **Report:** `https://ktzeurope.github.io/ktz-feeds/acerbis-report.json` – `in_feed`, `new`, `updated`, `waiting_translation` (čaká na limit prekladov), `skipped_not_migrated`, `conflicts` (farby rozdelené vo viacerých produktoch → beh skončí červeno a príde mail).
- **Varianty bez fotky vo feede:** spočítať `<VARIANT>` bez `<IMAGE_REF>` v `acerbis.xml` (po oprave má byť 0, ak Acerbis má aspoň skrytú fotku farby).
- **Zobrazenie v e-shope:** na stránke kategórie prejsť produkty a pozrieť, či majú dlaždice (`.advanced-parameter`) alebo `select` vo formulári `#product-detail-form`.
- **Zdroj Acerbis:** JSON `…/json/v22/motorsport/<kategória>/products?format=JSON&token=…` – pri produkte `Colors` (ColorCode) a `Images` (ColorCode, HiddenInWeb). Token je na stránke kategórie v odkaze Export a je viazaný na reláciu.

## SEO kategórie a podkategórií – vzor Kryty pod motor (skidplaty, 19. 12. 2026)

Takto je vyladená kategória **Kryty pod motor** (Shoptet id 21091, URL `/kategoria/motocyklove-kryty-pod-motor/`).
Každá ďalšia kategória Acerbis sa robí rovnako. Úpravy idú cez JS v karte fullgas.shop (fetch admin stránky → FormData →
`__csrf__` z `#react-widgets` data-common → POST → znova načítať a overiť).

### 1. Hlavná kategória (/admin/kategorie-detail/?id=N)
- **H1 (pole `title`):** „Kryty pod motor na enduro a motokros“. Text v menu (`linkText`, „Kryty pod motor“) a URL sa **nemenia**.
- **Title (`metaTitle`):** „Kryty pod motor na enduro a cross (skid plate) | Fullgas.shop“ – hlavné slovo + synonymum/EN výraz + značka obchodu.
- **Meta description:** čo to je, aké značky produktov (Acerbis, Cross Pro, Polisport, Zeta), plast/hliník, výber podľa značky a modelu, predajňa Senica.
- **Horný text (`description`):** 1 odsek – čo produkt chráni, aké značky a materiály máme, výzva „vyberte značku nižšie alebo model vo filtri“.
- **Spodný text (`secondDescription`):** H2 sekcie – *Plastový alebo hliníkový?* / *Ako vybrať na svoj motocykel* (model + ročník) / *Montáž a poradenstvo v Senici*.
- Nepísať nepravdy typu „pasujú na všetky značky“.

### 2. Podkategórie podľa značky = parametrické kategórie (Pokročilé SEO)
- Na webe vyzerajú ako bežné podkategórie, ale sú to kombinácie parametra **Motocykel** (Pokročilé SEO id **122**).
  Zoznam: `/admin/kombinacie-parametricke-kategorie/?id=122`, úprava `/admin/uprava-kombinacie/?id=<comboId>&cid=122`.
- ID kombinácií: BETA 24188, FANTIC 24191, GAS GAS 24194, HONDA 24197, HUSQVARNA 24200, KAWASAKI 24203, KTM 24206,
  SUZUKI 24209, YAMAHA 24212, ROYAL ENFIELD 24215, HUSABERG 27958, SHERCO 27961, TRIUMPH 27964, BIMOTA 27967, CFMOTO 27970, AJP 27973.
- **Nová značka:** `/admin/kombinacie-parametricke-kategorie/pouzitelne-kombinacie/?id=122` → POST `action=setNew`,
  `paramKeys[]`, `url[k]` = `kryty-pod-motor-<znacka>`, `title[k]` = „Kryty pod motor <Značka>“. Značka sa ponúkne až keď
  ju má aspoň jeden produkt v parametri Motocykel → najprv doplniť parametre produktom (bod 4).
- **Polia každej značky:** `title` „Kryty pod motor <Značka>“; `metaTitle` „Kryt pod motor <Značka> – skid plate na motorku | Fullgas.shop“;
  `metaDescription` „Kryty pod motor (skid plate) pre <Značka> <modely>. Plastové aj hliníkové, kompatibilita podľa modelu a ročníka. Predajňa a servis v Senici.“;
  `pageDescription` 1 odsek so značkou a jej modelmi (zo skutočných hodnôt filtra Model na stránke značky);
  `pageSecondDescription` H2 *Prečo kryt pod motor na <Značka>* / *Plastový alebo hliníkový kryt* / *Ako vybrať správny kryt*;
  `displayList` + `displayDetail` zapnuté.
- **Značka, ktorej produkty sú na webe skryté, sa vypne** (odškrtnúť `displayList` a `displayDetail`) – inak stránka
  ukazuje všetky produkty kategórie = duplicitný obsah. 19. 12. vypnuté: Sherco, Triumph, Royal Enfield. Zapnúť, keď
  sa ich produkty zviditeľnia.
- Texty sa píšu všeobecne pre všetky materiály v kategórii (nie len pre Acerbis plast).

### 3. Logá značiek
- Zdroj Wikimedia Commons / Wikidata (P154). Prerobiť na **štvorec 300×300 px, biele pozadie, okraj 6 px**, PNG,
  názov `logo-<znacka>-kryty.png`.
- Nahranie: POST `/admin/action/ParametricCategoryEdit/UploadImage/?id=<comboId>&cid=122` (polia `name`, `fieldName=image`,
  `__csrf__`, `Filedata`) → odpoveď `.data` = cesta (`/user/categories/orig/…`) → **uložiť ju do poľa `image`** formulára
  kombinácie (samotný upload obrázok nepriradí).
- Široké logá (Honda, Fantic, CFMOTO) sú v dlaždici menšie – Shoptet tam dáva štvorec, väčšie len úpravou šablóny.

### 4. Filtrovacie parametre produktov
- Každý produkt v kategórii musí mať **Motocykel / Model / Rok výroby** (Acerbis ich má z feedu, ostatné – Cross Pro,
  Zeta, Polisport… – doplniť ručne v admine, `informationParameterName[]` + `informationParameterValue[i][]`,
  existujúce hodnoty zachovať a len pridať).
- Formát hodnôt rovnaký ako Acerbis: Motocykel veľkými (`KTM`, `GAS GAS`), Model = `ZNAČKA MODEL` (`KTM EXC-F 250`,
  `HUSQVARNA FE 501`), Rok výroby = jednotlivé roky.
- Kontrola: filter Motocykel na hlavnej kategórii musí pokryť **všetky viditeľné produkty** (pri krytoch 83/83).
- Produkty, ktoré do kategórie nepatria (pri krytoch: chránič riadidiel Yamaha PW50, 2× Polisport PDS Protector), presunúť – čaká na Filipa.

### 5. Filter Model až po výbere značky (CSS v Nastavenia › HTML kódy › hlavička)
- Filter **Motocykel** = `.filter-section-parametric-id-209`, **Model** = `.filter-section-parametric-id-224` (ID sú pri inej kategórii iné – zistiť na webe).
- Model je skrytý, kým nie je zaškrtnutá značka; po zaškrtnutí ukáže **len modely zaškrtnutej značky** (pravidlo
  pre každú značku: `#category-filter-hover:has(.…-209 input[value="KTM"]:checked) .…-224 fieldset > div:has(> input[name="pv[]"][value^="KTM "]:not(:disabled)) {display:block}`).
- Pravidlá musia vychádzať z **zaškrtnutých inputov v `#category-filter-hover`** (`:has()`), nie z triedy `body` – Shoptet
  pri AJAX prechode medzi značkami nechá starú triedu `body`.
- Na stránkach značiek (`body.subtype-category-parametric`) sa skryjú neaktívne (disabled) modely.
- Motocykel je nad Modelom (CSS `order` vo flexe filtrov).
- **Nová značka = pridať do CSS jej riadok**, inak sa jej modely po zaškrtnutí nezobrazia.
- **Filter sa musí kategórii priradiť:** Nastavenia › Parametre na filtrovanie › Model (`/admin/parametricky-filter-detail/?id=224`),
  Motocykel (id 209), Rok (id 230) – zaškrtnúť kategóriu a uložiť tlačidlom „Uložiť“ (POST cez fetch nefunguje, `addedPageIds` dopĺňa JS).
  Bez toho sa filter v kategórii nezobrazí, aj keď produkty parameter majú. Vzor skidplate: Model + Motocykel áno, Rok nie
  (feed posiela „Rok výroby“, ktorý nie je filtrovací; starý „Rok“ majú len staré produkty → neúplný filter).
- **21. 12. 2026:** Model (224) aj Motocykel (209) priradené všetkým 12 kategóriám feedu (21091, 21163, 22192, 21088, 21097,
  23202, 22186, 23199, 20830, 21106, 20872, 690); Rok (230) ostal len pri 21091 (vypnutý pri 21088, 21106, 21163).
  Strom kategórií v detaile filtra sa načítava postupne – zbaliteľné vetvy (Nádrže, Rám › Kývna vidlica, Sedadlá, Riadidlá,
  Ochrana brzdového kotúča) treba rozbaliť kliknutím na `span.node-closed`, inak checkbox podkategórie neexistuje.
- **HTML kódy majú limit 8192 znakov na pole.** Hlavička (6 217) obsahuje pôvodné riadky značiek + BENELLI, ďalších 22 značiek
  (DUCATI … BUELL, aj „Univerzálny“) je v **pätičke** v bloku „Filter Model: dalsie znacky“ – pätička má 8 056/8 192, je takmer plná.
  Ďalšia značka už nevojde → treba skrátiť pravidlá (napr. jedno pravidlo so zoznamom selektorov) alebo externý CSS súbor.

### 6. Parametrické kategórie podľa modelu (Pokročilé SEO id 125)
- 166 kombinácií model × kryty, SEO vyplnené (title, metaTitle, metaDescription, pageDescription), ale URL sú
  **301 presmerované na stránky značiek**. Rozhodnutie 19. 12.: **nechať, nemazať, nemeniť.**

**Dlaždice značiek v kategórii (Filip 22. 12. 2026):** v kategóriách Acerbis (plasty) zobrazovať v zozname (displayList)
najviac **8 hlavných MX/enduro značiek**: KTM, Husqvarna, Gas Gas, Honda, Yamaha, Kawasaki, Suzuki, Beta (ak má značka stránku).
Ostatné stránky značiek ostávajú (displayDetail, SEO, logo), len bez dlaždice. Platí pre kryty pod motor (122), kryty motora (155),
blastre (86) a každú ďalšiu kategóriu. Pitbike kategórie (motor, vek) sa neredukujú.
Logá dlaždíc = **štvorcový znak značky orezaný bez okrajov** (Filip 22. 12.), súbory `znak-<znacka>.png` 300×300: Gas Gas „G“,
Honda krídlo, Husqvarna koruna, Suzuki „S“, Yamaha ladičky (Wikimedia Commons), Beta červený znak; Kawasaki = aktuálny okrúhly znak „River Mark“ (2020+, nie staré „K“); KTM znak nemá →
nápis na oranžovom štvorci. Nahraté v 86, 122 aj 155.

### Checklist pre novú kategóriu (po schválení návrhu)
1. Hlavná kategória: H1, title, meta, horný a spodný text (menu text a URL nechať).
2. Doplniť Motocykel / Model / Rok výroby všetkým ne-Acerbis produktom; skontrolovať pokrytie filtra.
3. Parametrické SEO podľa značky (nový parameter v Pokročilom SEO, ak ešte nie je – najprv pozrieť `/admin/parametricke-kategorie/`, často už existuje) – všetky značky s produktmi, texty podľa vzoru, display zapnuté. **Robí sa pri každej novej kategórii Acerbis.**
4. Značky so skrytými produktmi vypnúť.
5. Logá 300×300 nahrať a uložiť do `image`.
6. CSS filtra Model (ID sekcií filtrov tejto kategórie, riadok na každú značku).
7. Produkty, ktoré do kategórie nepatria → návrh na presun.
8. Kontrola na webe: H1, title, meta, počet produktov na stránkach značiek, logá, filter Model po kliknutí na značku aj po AJAX prechode medzi značkami.

## Nová kategória Acerbis – postup

1. Na marketing.acerbis.it zistiť ID kategórie (napr. Skid Plates = 10029).
2. V Shoptete zistiť ID cieľovej kategórie a jej celú cestu.
3. **SEO a vyladenie kategórie (vždy, pred feedom)** – návrh dať Filipovi na schválenie, meniť až po „áno“:
   - údaje: Collabim (projekt fullgas.shop 217413 – kľúčové slová, pozície, impresie), súčasný title/meta/texty kategórie,
     značky a názvy produktov v kategórii, susedné kategórie (jednotný štýl názvov),
   - **názov kategórie** (H1, menu) – jednotne so susednými (napr. „… na enduro a motokros“); URL meniť len s 301,
   - **title, meta description, horný a spodný text** (TinyMCE description/secondDescription, `tinymce.triggerSave()`),
   - **názvy produktov** – šablóna vo feede: `product_noun` + Acerbis + model + roky + „(aj …)“; podstatné meno musí
     sedieť s tým, čo produkt naozaj je (napr. len spojka / len zapaľovanie / sada) – pri rozdielnych typoch v jednej
     kategórii podstatné meno podľa EN názvu produktu,
   - `short_intro` (krátky popis) a nadpisy popisu,
   - parametrické SEO stránky podľa značky, logá, filtre a CSS filtra Model – **presne podľa sekcie „SEO kategórie a podkategórií – vzor Kryty pod motor“ nižšie** (checklist na konci sekcie),
   - Shoptet páruje kategóriu podľa **názvu** → názov kategórie zafixovať v Shoptete **pred** krokom 4 a 5,
     neskoršie premenovanie = najprv `config.yaml`, inak vznikne duplicitná kategória.
4. Do `config.yaml` → `acerbis.categories` pridať blok podľa vzoru `kryty` (`acerbis_category`, `shoptet_category_id`, `category_text` s `>>` pred poslednou úrovňou, `default_category`, `product_noun`, `short_intro`, `web_listing` – stránka kategórie na www.acerbis.com, bez nej nevzniknú novinky, `min_items`).
5. Skontrolovať, či v Shoptete už nie sú farby tej kategórie ako **samostatné produkty** → tie treba najprv zlúčiť na varianty (inak sa preskočia):
   hlavný produkt (skladom → viditeľný → čierny) si nechá ID a URL, ostatné farby: kód + `-OLD`, skryť, sklad 0;
   jednorazový import variantov cez GUID hlavného produktu (ceny, sklad, VOC cenníky z pôvodných produktov);
   301 zo starých URL na hlavný produkt a overiť; `-OLD` produkty Filip zmaže ručne.
6. Skontrolovať `COLOR_SK` v `feeds/acerbis.py` – nová farba, ktorá tam nie je, príde do Shoptetu v angličtine.
7. Push → workflow beží hneď → skontrolovať `acerbis-report.json` a počet variantov bez fotky.
8. Po importe do Shoptetu skontrolovať zobrazenie (dlaždice), názvy, ceny noviniek a dostupnosť (Momentálne nedostupné / 5-7 dní).

### Kategórie vo feede

| config | Acerbis | Shoptet | stav |
|---|---|---|---|
| `kryty` | Skid Plates 10029 | Kryty pod motor na enduro a motokros (21091) | od 19. 12. 2026 |
| `kryty_motora` | X-Power 10037 (www.acerbis.com: Clutch / ignition cover protection) | Kryty motora na enduro a motokros (21163, URL /kryty-motora-na-motorku/) | od 20. 12. 2026 |
| `nadrze` | Tanks 28 – len podkategórie podľa značky (`acerbis_subcategories`) | Palivové nádrže na motorku (22192, URL /palivova-nadrz-na-motorku/) | od 21. 12. 2026 |
| `chranice_ruk` | Handguards 10120–10124 (`sources` s `params.Typ`) | Blastre na motorku – chrániče rúk a páčok (690, URL /blastre-na-motorku/) | v configu (dátum neoverený) |

**Kryty motora (20. 12. 2026):** každý X-Power = sada krytu spojky aj zapaľovania (obe strany) → `product_noun` „Kryty motora“.
Kategória premenovaná (predtým „Kryty spojky a zapaľovania na motorku“), nové title/meta/texty. „Veko“ do názvu nedávať –
veko spojky je samotný diel motora (iná kategória). V kategórii sú aj produkty Polisport – tie feed nerieši.
Zlúčenie: 63 farebných produktov → 32 produktov s variantmi, 39 starých `-OLD` zmazaných 20. 12., 39× 301 overené.
Prvý beh feedu: 37 produktov (32 aktualizácia, 5 noviniek s cenou), 0 preskočených, 0 konfliktov.
Kľúčové slová v Collabime: tag `kryty-motora`.
SEO podľa vzoru skidplate (20. 12. 2026): hlavná kategória (H1, title, meta, horný text s výzvou „vyberte značku“, spodný
text H2), parametrické kategórie podľa značky = Pokročilé SEO **id 155** (Kryty motora: Motocykel), URL `/kategoria/kryty-motora-<znacka>/`.
ID kombinácií: APRILIA 25115, BETA 25118, FANTIC 25121, HONDA 25124, HUSQVARNA 25127, KTM 25130, SUZUKI 25133,
YAMAHA 25136, ROYAL ENFIELD 25139, GAS GAS 25142. Polia podľa vzoru (title „Kryty motora <Značka>“, metaTitle
„Kryty motora <Značka> – Acerbis X-Power | Fullgas.shop“, meta, pageDescription s modelmi, pageSecondDescription H2
*Prečo kryty motora na <Značka>* / *Acerbis X-Power* / *Ako vybrať správny kryt*). Logá prevzaté z krytov pod motor
(`/user/categories/orig/logo-<znacka>-kryty.png` → upload ako `logo-<znacka>-kryty-motora.png`). Zapnuté: Beta, Fantic,
Gas Gas, Honda, Husqvarna, KTM, Yamaha; vypnuté (skryté produkty): Suzuki, Aprilia (bez loga), Royal Enfield.
CSS filtra Model je spoločné pre všetky kategórie (parameter 209/224) – doplnené riadky APRILIA, ROYAL ENFIELD, TRIUMPH, SHERCO.
**Po prvom importe feedu:** zapnúť značky, ktoré majú viditeľné produkty (Suzuki DR-Z4S, CFMoto 450 MT – CFMOTO kombinácia
ešte neexistuje, pridať cez pouzitelne-kombinacie), skontrolovať filter Model (produkty dostanú Model až z feedu)
a starý parameter „Rok“ (id 230) vs. „Rok výroby“ z feedu.
**21. 12. 2026 po importe hotové:** filter Model (224) priradený kategórii 21163, filter Rok (230) odobratý; zapnuté Suzuki,
pridané CFMOTO (kombinácia 27979, logo, texty); Aprilia a Royal Enfield ostávajú vypnuté (bez viditeľných produktov).

**Palivové nádrže (20. 12. 2026):** Acerbis Tanks (28) obsahuje aj viečka, kohúty, montážne sady, aux nádrže a príslušenstvo →
config `acerbis_subcategories` berie len podkategórie podľa značky (116 nádrží / 240 farieb). **Nová značka u Acerbis = doplniť
do zoznamu**, inak sa jej nádrže nedostanú do feedu. Kód farby nádrží má bodku (`090.700`, `120.700`) – opravený regex cien
z acerbis.com (`color-090.700.svg`). Nové farby v `COLOR_SK`: `natural 700`/`clear` = **priesvitná**, `black 700` = čierna atď.
Názov produktu má objem z EN názvu (`name_capacity: true` → „… – 12 l“). Kategória premenovaná na „Palivové nádrže na motorku“
(menu „Palivové nádrže“, URL bez zmeny), nové title/meta/horný a spodný text (bez sľubu montáže – servis robí len pneumatiky a pitbike).
Zlúčenie: 198 farebných produktov → 90 produktov s variantmi (hlavný = sklad → viditeľný → čierny), 108 `-OLD` (99 farieb
+ 9 starých kódov, ktoré Acerbis už nemá: `0013551.*.700`, `0022566.090/.120`, `0022761.*.700`, `0022925.*.770`, `0023172.120`),
301 zo starých URL. Opravené kódy: `0023950.121` (preklep, čierna) → `0023950.090.700`, `0023950.120` → `.120.700`,
`0017468.120.700` → `0017468.120`. Všetky nádrže zviditeľnené (Filip 20. 12.), produkty len v kategórii 22192.
Ceny a VOC40/VOC20 sa preniesli z pôvodných produktov (pozor: štandardná cena je väčšinou 399,95 – nie cena Acerbis).
Kľúčové slová v Collabime: tag `nadrze`.
**Po prvom importe feedu:** Pokročilé SEO podľa značky (parameter Motocykel pre kategóriu 22192 ešte neexistuje – založiť),
texty značiek, logá, display podľa viditeľných produktov, kontrola filtra Model (CSS 209/224 je spoločné).

**Blastre / chrániče rúk (22. 12. 2026):** kategória 690 premenovaná na „Blastre na motorku – chrániče rúk a páčok“
(URL bez zmeny, menu „Blastre na motorku“), nové title/meta/horný a spodný text (H2). Collabim: *blastre na motorku* 90,
*chrániče rúk na motorku* 50, *blastre* 30, *chrániče páčok na motorku* 30, *blastre ktm* 20; „otvorené/uzavreté blastre“ bez hľadanosti.
**Parameter Typ (filter 58) je spoločný s pneumatikami** (Motocross, Enduro, Dual road, Cestná, Classic) – hodnoty sa NEPREMENOVÁVAJÚ,
blastre majú vlastné hodnoty: *Otvorené (motocross)* / *Uzavreté s výstuhou (enduro)* / *Montážne sady* / *Náhradné diely*.
Feed posiela Typ pre Acerbis podľa sekcie Marketing Tool (`sources[].params`, prvý zdroj vyhrá: montážne sady → náhradné diely →
uzavreté → otvorené). Informačný parameter s rovnakým názvom ako filtrovací (Typ, Motocykel, Model) Shoptet uloží do filtra.
Ne-Acerbis produkty (16) nastavené ručne 22. 12. (Barkbusters VPS, Ufo Claw, Polisport Integral, Racetech Raptor, ZETA Armor = uzavreté;
Ufo Flame, ZETA Impact, „Dual road biele“, „s držiakmi modré“ = otvorené; Barkbusters kit = montážne sady).
Úprava informačných parametrov produktu cez POST formulára `/admin/produkty-detail/` – parametre sa párujú podľa PORADIA polí
`informationParameterName[]` / `informationParameterValue[i][]`; celý blok treba poskladať nanovo v pôvodnom poradí (inak sa hodnoty posunú).
Pokročilé SEO **id 86** (Motocykel): URL bez kategórie (`/blastre-ktm/`), title (= H1 aj text dlaždice v kategórii, Filip chce krátky) „Blastre na <Značka>“ / „Univerzálne blastre“,
metaTitle „Blastre <Značka> – chrániče rúk a páčok | Fullgas.shop“, displayDetail zapnuté pre 22 značiek + Univerzálne; dlaždice v kategórii (displayList) len 8 hlavných MX/enduro značiek
(KTM, Husqvarna, Gas Gas, Honda, Yamaha, Kawasaki, Suzuki, Beta) – 24 dlaždíc zaberalo celú stránku (Filip 22. 12.). Nové kombinácie: KOVE 27982, ROYAL ENFIELD 27985, BIMOTA 27988, CFMOTO 27991, VENT 27994,
STARK FUTURE 27997 (URL /blastre-stark/). Zmazané staré kombinácie s 0 produktmi: ROYAL, STARK, Supermoto (301 /blastre-supermoto/ → kategória).
Logá `logo-<znacka>-blastre.png` 300×300 (z krytov pod motor; Aprilia, Ducati, Rieju, TM z Wikimedia Commons, Kove, Vent, Stark Future len text názvu – dlaždica bez loga vyzerá zle). BMW a Morini bez zmeny.
Pokročilé SEO **id 83** (Typ, hotové 25. 12.): staré kombinácie zmazané, nové *Uzavreté blastre na enduro* (28039, URL
`enduro-blastre-na-motorku`) a *Otvorené blastre na motokros* (28036, URL `blastre-na-motocross`) so SEO textom, obrázkom produktu
(Acerbis Tri-Fit / X-Force) a dlaždicou v kategórii; staré URL (náhradné diely, montážna sada, dual road, pitbike, ATV) 301 na
kategóriu (s `/kategoria/` aj bez). 5 starších produktov Acerbis mimo feedu (výstuha Supermoto, rozpery Rally, Optional/Uniko ATV/
Tenere kit) nastavené ručne. Staré hodnoty „Náhadné diely“/„Montážna sada“ ostali v parametri Typ bez produktov blastrov.
**Prelinkovaná kategória (22. 12.):** blastre ostávajú v Riadidlách (690), v Plastoch a ochranných prvkoch (20935) je prázdna kategória
„Blastre“ (id 28000, URL `/kategoria/blastre-presmerovane/`) + 301 na `/kategoria/blastre-na-motorku/` – dlaždica pre ľudí, ktorí blastre
hľadajú v plastoch (Filip tak rieši viac kategórií). Obrázok kategórie: POST `/admin/action/CategoryDetail/UploadImage/?id=N`
(name, fieldName=image, __csrf__, Filedata) a potom uložiť formulár kategórie s poľom `image` = vrátená cesta (orig). Renthal Clean Grips (kryty rukovätí) v kategórii nepatria – riešiť s Filipom.

**Ceny podľa acerbis.com (23. 12. 2026, Filip):** `acerbis.update_prices: true` – predajná aj štandardná cena existujúcich
variantov = cena z www.acerbis.com (produkty, ktoré acerbis.com nepredáva, sa nemenia). V automatickom importe #82 musí byť
zapnuté **Cena** aj **Štandardná cena** – 22. 12. bola zapnutá len štandardná, ráno 23. 12. preto vznikli falošné zľavy
(preškrtnutá cena Acerbis nad starou predajnou); opravené ručným importom 23. 12. 23:00. Report má `price_changes` (kód, stará,
nová), porovnanie acerbis.com vs. acerbis4you je v `acerbis-ceny.csv` na Pages.
**Export Shoptetu 403 (23. 12.):** Shoptet občas vráti 403 aj pri 1 stiahnutí denne. Workflow skúša 3× (po 2 min) a pri
neúspechu použije export z predošlého dňa (actions/cache restore-keys). Starší export môže mať starý názov premenovanej
kategórie -> `acerbis.export_renames` v config.yaml (feeds/shop_cache.py ho nahradí); po premenovaní v exporte riadok zmazať.

**Dlaždice značiek – Sady plastov a Nádrže (25. 12. 2026):** Filip chce dlaždice len pri sadách plastov a nádržiach (ostatné
kategórie Acerbis bez stránok podľa značky). Nádrže = Pokročilé SEO **id 202** (urobila iná relácia, 8 značiek, `znak-*-nadrze.png`).
Sady plastov = **id 205** (Motocykel), kombinácie BETA 28042, GAS GAS 28045, HONDA 28048, HUSQVARNA 28051, KAWASAKI 28054,
KTM 28057, SUZUKI 28060, YAMAHA 28063; URL `/kategoria/sady-plastov-<znacka>/`, title „Sady plastov na <Značka>“, metaTitle
„Sady plastov <Značka> – kompletné plasty Acerbis | Fullgas.shop“, logá `znak-<znacka>-plasty.png`. Nová kombinácia SEO: formulár
`/admin/pridat-kombinaciu-parametrov/` (vybrať kategóriu, zaškrtnúť params[209], odoslať). Pozor: parameter Motocykel má aj hodnotu
„GAS“ (102548) vedľa „GAS GAS“ – rozdelená značka, neopravené.

### Poučenia zo zlúčenia (platí pre ďalšie kategórie)

- Kódy oranžovej KTM majú tvar `KÓD.011.016` (Acerbis ColorCode `011.016`) – pri hľadaní produktov nefiltrovať len `\d{7}\.\d{3}`,
  inak sa prehliadnu (stalo sa 20. 12.).
- Hľadať aj skryté produkty (`detailOnly`, nie sú v zozname kategórie na webe) – brať z exportu Shoptetu, nie z webu.
- Import podľa GUID **nepridá nový variant** k produktu, ktorý už má varianty – Shoptet ho založí ako NOVÝ produkt.
  Do SHOPITEM treba dať aj jeden existujúci variant (CODE + Farba), podľa neho sa produkt spáruje.
- SHOPITEM bez `NAME` pri nespárovanom produkte = chyba EMPTY_NAME.
- 20. 12. omylom vzniklo 10 skrytých produktov s variantom `KÓD.011.016-CHYBA` – 20. 12. zmazané spolu s 39 `-OLD` (Kryty motora).
- Kód v Shoptete môže mať preklep (0023950.121 s názvom „| 0023950.090“) – pred zlúčením porovnať kódy s farbami Acerbis
  aj s názvom produktu.
- Časté sťahovanie exportu Shoptetu (36 MB) vedie k 403 aj pre GitHub beh – počas migrácie sťahovať export čo najmenej.

## Otvorené

- **Duplicitné produkty** v Kryty pod motor (pravdepodobne staré produkty, ktoré sa nezlúčili):
  - Beta RR 250/300 2T 2018–2019: URL bez prípony (select, skladom) a URL s `-3` (dlaždice),
  - Honda CRF450R: produkty s `-3` a `-4`.
- Beta 0023920 čierna: Marketing Tool ju už neukazuje, v exporte je len so skrytými fotkami – možno ju Acerbis už nevyrába (neoverené).
- Čas automatického importu v Shoptete – neoverený.
- Či sa pri dostupnosti `Momentálne nedostupné` (systémová, id -3) dá v Shoptete objednať – neoverené (20. 12. 2026).
- Či GitHub posiela mail o novom issue – mal by (cc @ktzeurope v texte), neoverené.
- Parameter `Farba`: duplicitné významy `KTM oranžová` (1×) vs. `oranžová KTM` (12×), `šedá` vs. `sivá`; nefarebné hodnoty `Pravé`, `Ľavé`, `Farba 264–267` (po 1 produkte); 442 nepoužívaných hodnôt (tlačidlo „Zmazať nepoužívané hodnoty“).
