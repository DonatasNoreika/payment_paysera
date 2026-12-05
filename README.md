# Mokėjimo tiekėjas: Paysera – Odoo 18 modulis `payment_paysera`

Prideda **Paysera Checkout** (WebToPay) mokėjimus prie Odoo 18 svetainės. Pirkėjas apmokėjimo
puslapyje pasirenka „Paysera (bankai, kortelės)“, nukreipiamas į Paysera, kur pasirenka banką ar
kortelę, o po mokėjimo grįžta į svetainę. Stripe lieka kaip antras mokėjimo būdas.

## Kaip veikia

1. **Nukreipimas.** Odoo sukuria mokėjimą (pvz. `S00042`) ir nukreipia pirkėją į
   `https://bank.paysera.com/pay/?data=…&sign=…`. `data` – užkoduoti parametrai (projekto ID,
   užsakymo nr., suma centais, EUR, kalba LIT, pirkėjo vardas, el. paštas, šalis, grįžimo adresai),
   `sign` – `md5(data + projekto slaptažodis)`.
2. **Callback (patikimas šaltinis).** Paysera serveris kreipiasi į
   `https://JŪSŲ-SVETAINĖ/payment/paysera/callback`. Modulis patikrina parašą (`ss1`) arba
   iššifruoja duomenis (jei projekte įjungtas šifravimas), patikrina projekto ID, sumą ir valiutą ir
   atsako `OK`. Būsena `1` → mokėjimas atliktas; `2`, `4` → laukiama; `0` → atšauktas.
3. **Užsakymo patvirtinimas.** Kai mokėjimas atliktas, `ecourses_checkout` po ~1 min. paleidžia
   užsakymų patvirtinimą: užsakymas tampa „Pardavimo užsakymu“, pirkėjas įrašomas į kursą. Jei
   pirkėjas grįžta į svetainę anksčiau, patvirtinama iškart (puslapis `/payment/status`).
4. **Grįžimas.** `accepturl` → `/payment/paysera/accept` (jei Paysera perduoda duomenis, jie
   apdorojami taip pat kaip callback) → `/payment/status`. `cancelurl` →
   `/payment/paysera/cancel` → mokėjimas atšaukiamas, pirkėjas mato mokėjimo būsenos puslapį ir gali bandyti dar kartą.

## Diegimas

> Pirmiausia pasidarykite duomenų bazės kopiją.

1. Nukopijuokite katalogą `payment_paysera` į tą patį addons katalogą, kur yra `ecourses_checkout`:
   ```bash
   sudo cp -r payment_paysera /opt/odoo/custom-addons/
   sudo chown -R odoo:odoo /opt/odoo/custom-addons/payment_paysera
   sudo systemctl restart odoo
   ```
   (Kelias ir paslaugos pavadinimas gali skirtis: žr. `addons_path` faile `/etc/odoo/odoo.conf`.
   Windows: kopijuoti į `server\odoo\addons` ir perkrauti Odoo paslaugą.)
   Papildomų Python bibliotekų nereikia (naudojama `cryptography`, kuri jau yra su Odoo).
2. Odoo: Nustatymai → Aktyvuoti kūrėjo režimą → Programos → **Atnaujinti programų sąrašą** →
   nuimkite filtrą „Programos“ → ieškokite „Paysera“ → **Aktyvuoti**.
3. Svetainė → Konfigūracija → **Mokėjimo tiekėjai** → **Paysera**:
   - **Paysera projekto ID** ir **Paysera projekto slaptažodis** (žr. žemiau);
   - **Būsena: Testavimo režimas** pirmiems bandymams;
   - **Paysera puslapio kalba**: Lietuvių (numatyta);
   - skirtukas „Konfigūracija“: **Paskelbta** (kad būtų matoma svetainėje), mokėjimo būdas
     „Paysera (bankai, kortelės)“ įjungtas;
   - jei įdiegtas apskaitos modulis, skirtuke „Konfigūracija“ parinkite **Mokėjimų žurnalą**
     (pvz. „Paysera“ banko žurnalą), kad gauti mokėjimai būtų užregistruoti apskaitoje.
4. Atlikite bandomąjį pirkimą (žr. „Testavimas“). Tada perjunkite būseną į **Įjungta**.

## Paysera projekto nustatymai

Paysera savitarnoje (paysera.lt → Verslui → Projektai ir veiklos → jūsų projektas):

1. **Projekto ID** ir **projekto slaptažodis**: „Bendrieji projekto nustatymai“. Slaptažodis
   įrašomas tik Odoo (jo niekam nesiųskite).
2. **Svetainės adresas**: `https://ecourses.lt` (Paysera reikalauja patvirtinti svetainės nuosavybę,
   pvz. failu ar meta žyma – vykdykite savitarnos nurodymus).
3. **Callback adresas** atskirai nenustatomas: modulis kiekvienoje užklausoje perduoda
   `callbackurl = https://ecourses.lt/payment/paysera/callback`. Svarbu, kad:
   - adresas būtų pasiekiamas iš interneto (be slaptažodžio, be IP ribojimų, galioja HTTPS
     sertifikatas);
   - Odoo **web.base.url** (Nustatymai → Techniniai → Sistemos parametrai) būtų
     `https://ecourses.lt`, ne `http://localhost:8069` – iš jo sudaromi visi trys adresai.
     Rekomenduojama įjungti `web.base.url.freeze = True`.
   - jei Odoo už nginx, `proxy_mode = True` konfigūracijoje.
4. **„Leisti testinius mokėjimus“** (Allow test payments): įjunkite testavimo laikotarpiui.
   Modulis gyvame režime test mokėjimų nepriima (jie neatveria kurso), bet po testų šią parinktį
   vis tiek išjunkite.
5. **Šifruoti callback duomenis** (jei siūloma): galima įjungti – modulis palaiko abu būdus.
6. Mokėjimo būdų rinkinį (bankai, kortelės) nustatote Paysera projekte; Odoo rodo vieną mygtuką
   „Paysera (bankai, kortelės)“.

## Testavimas

1. Odoo: Paysera tiekėjas **Testavimo režime**, Paysera projekte įjungti testiniai mokėjimai.
2. Svetainėje įsidėkite kursą į krepšelį → apmokėjimas → „Paysera (bankai, kortelės)“ → Paysera
   puslapyje pasirinkite testinį mokėjimą.
3. Po grįžimo: Svetainė → Užsakymai – užsakymas „Pardavimo užsakymas“, mokėjimas „Atliktas“,
   kursas atsiveria pirkėjui (eLearning → kursas → Dalyviai).
4. Jei nepavyko: Nustatymai → Techniniai → Žurnalai / serverio žurnalas, ieškokite „Paysera“.
   Dažniausia priežastis – neteisingas `web.base.url` arba callback adresas nepasiekiamas.

Automatiniai testai (vietinėje Odoo 18 kopijoje):
```bash
odoo-bin -d TESTINE_BAZE -i payment_paysera --test-tags /payment_paysera --stop-after-init
```
18 testų: nukreipimo forma ir parašas, callback (teisingas, neteisingas, suklastotas, kito projekto,
užšifruotas, neteisinga suma, nežinomas užsakymas, test mokėjimas gyvame režime, būsenos 0/1/2/3),
grįžimas ir atšaukimas, bei visas kelias su `ecourses_checkout`: krepšelis → Paysera → callback →
užsakymas patvirtintas → kursas atsiveria.

## Prielaidos

- **Tik EUR.** Kitomis valiutomis Paysera nesiūloma (galima išplėsti `const.SUPPORTED_CURRENCIES`).
- **Kalba LIT** visiems pirkėjams (numatyta). Parinktis „Pagal pirkėjo kalbą“ – LIT/ENG/RUS/LAV/
  EST/POL/GER pagal pirkėjo Odoo kalbą.
- **Parašo tikrinimas:** tikrinamas `ss1` (`md5(data + slaptažodis)`) arba AES-256-GCM šifravimas.
  RSA parašai `ss2`/`ss3` netikrinami (reikėtų parsisiųsti Paysera viešąjį raktą); `ss1` užtenka,
  nes slaptažodį žino tik Paysera ir Odoo.
- Specifikacijos versija **1.6** (`amount`/`currency` callback'e centais).
- Callback suderinamumas patikrintas su oficialia Paysera PHP biblioteka `lib-webtopay`
  (ji priima mūsų testuose sugeneruotus pasirašytus ir užšifruotus callback'us). **Su tikru Paysera
  projektu nebandyta** – tai pirmas žingsnis po įdiegimo testavimo režime.
- **Grąžinimai** (refund) per Odoo nesiunčiami. Jei Paysera praneša apie grąžinimą (būsena 5),
  užsakyme įrašoma pastaba, o kreditinę sąskaitą reikia sukurti rankiniu būdu.
- Vienas mokėjimo būdas „Paysera (bankai, kortelės)“; konkretus bankas renkamas Paysera puslapyje.
- `paytext` (mokėjimo paskirtis) nesiunčiamas – Paysera naudoja numatytąjį tekstą su užsakymo nr.

## Išdiegimas

Programos → Paysera → Išdiegti. Paysera tiekėjas pašalinamas iš mokėjimo būdų (jei jau buvo mokėjimų – išjungiamas), esami mokėjimai ir užsakymai
lieka.
