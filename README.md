# Release Manager (RM)

Interní webová aplikace pro evidenci testování nových verzí **NIS Chameleon** před nasazením. Spravuje testovací scénáře a skupiny, přiděluje testy hlavním testerům a zástupcům, zaznamenává výsledky a poskytuje přehled a souhrnný PDF report.

## Technické řešení

- Python 3.12, FastAPI a serverem renderované Jinja šablony
- SQLite v WAL režimu
- lokální účty, Argon2 hash hesel a podepsaná session cookie
- PDF generované knihovnou ReportLab; DejaVu fonty pro českou diakritiku jsou součástí aplikace (licence v `app/fonts/LICENSE-DejaVu.txt`)
- Docker obraz běžící jako non-root uživatel
- žádný externí JavaScript, CDN, AD/SSO nebo cloudová služba; písma i jediný malý skript (`app/static/app.js`) jsou součástí aplikace
- designový systém v `app/static/app.css` a `app/templates/_ui.html`, popis v [`docs/design-system.md`](docs/design-system.md), pravidla textů v [`docs/ux-texty.md`](docs/ux-texty.md)

## Funkce

- role **Administrátor**, **Tester** a **Dohled**, včetně kombinace rolí u jednoho účtu
- správa uživatelů, vynucená změna výchozího hesla a minimální délka hesla 12 znaků
- skupiny s hlavním testerem a libovolným počtem zástupců; zástupce může testovat kdykoli
- scénáře s názvem, popisem, kroky a očekávaným výsledkem; tester může přidat scénář do vlastní skupiny
- archivace skupin a scénářů bez mazání historických výsledků
- hlavní a přírůstkové verze se třímístným číslem, dvoudenním termínem a souběhem více přírůstkových verzí
- předvyplnění dokončených blokrů z hlavní verze do nové přírůstkové verze s možností úpravy rozsahu
- seznam čekajících testů, výsledky `úspěšný / neúspěšný / nelze otestovat`, poznámky a až pět obrázkových příloh
- povinný HTTP(S) odkaz na helpdesk a rozhodnutí o blokru u neúspěšného testu
- dvojí slepá kontrola na skupině nebo konkrétním scénáři, ad hoc delegace a evidence rozporů včetně rozhodnutí
- audit každé změny potvrzeného výsledku a překvalifikace blokru
- přehled aktuální hlavní verze: co brání nasazení a matice scénářů a verzí se zvýrazněním testů po termínu
- souhrnný PDF report hlavní verze a jejích přírůstkových verzí
- označení verze za nasazenou, zamítnutou nebo staženou; nasazením se příslušné výsledky uzamknou

Všechny časy se ukládají a zobrazují v **UTC**.

## Rychlé spuštění v Dockeru na loopbacku

1. Vytvořte konfiguraci:

   ```bash
   cp .env.example .env
   python -c 'import secrets; print(secrets.token_urlsafe(48))'
   ```

   Výstup použijte jako `RM_SECRET_KEY` v `.env`. Nastavte také jedinečné výchozí `RM_ADMIN_PASSWORD` s nejméně 12 znaky.

2. Sestavte a spusťte aplikaci pouze na loopback rozhraní hostitele:

   ```bash
   docker compose -f compose.yaml -f compose.loopback.yml up --build
   ```

3. Otevřete `http://127.0.0.1:8000` a přihlaste se údaji `RM_ADMIN_USERNAME` a `RM_ADMIN_PASSWORD`. Aplikace vynutí změnu výchozího hesla.

Loopback override je určen pro zprovoznění a lokální kontrolu. Pro běžný interní provoz použijte postup níže.

## Nasazení pouze do vnitřní sítě

Výchozí `compose.yaml` **nepublikuje žádný port na hostiteli**. Kontejner je dostupný pouze na privátní Docker síti `rm_internal` pod adresou `http://rm:8000`.

```bash
docker compose up --build -d
```

Připojte interní reverse proxy do stejné Docker sítě `rm_internal` a nasměrujte ji na `rm:8000`. Proxy i aplikace mají být dostupné pouze z vnitřní sítě podle síťové politiky organizace. Nepublikujte aplikaci přímo na veřejný interface.

Pokud proxy poskytuje HTTPS, nastavte v `.env`:

```dotenv
RM_SECURE_COOKIES=true
```

Po prvním vytvoření administrátorského účtu můžete hodnotu `RM_ADMIN_PASSWORD` z `.env` odstranit a Compose znovu spustit. Databáze zůstane ve volume `rm_data`; heslo se nadále spravuje výhradně v aplikaci administrátorem.

## Prvotní nastavení

1. V **Správa → Uživatelé** vytvořte testery a případně dohled. Uživatel může mít více rolí.
2. V **Správa → Skupiny** nastavte hlavní testery a zástupce.
3. V **Správa → Scénáře** vytvořte testovací scénáře.
4. V **Správa → Verze** založte hlavní verzi. Do rozsahu se zařadí všechny aktivní scénáře aktivních skupin.
5. Testeři uvidí práci v **Moje testy**. Nový scénář přidaný testerem se automaticky zařadí do otevřených hlavních verzí.
6. U blokru založte přírůstkovou verzi. Formulář předvyplní dokončené blokry z hlavní verze; výběr před uložením upravte podle potřeby.
7. V **PDF reporty** exportujte podklad pro rozhodnutí. Po ústním schválení administrátor v detailu verze zapíše schvalovatele a datum a označí verzi za nasazenou.

## Konfigurace

| Proměnná | Výchozí hodnota | Význam |
|---|---|---|
| `RM_SECRET_KEY` | povinná | Tajný klíč pro podepisování sessions, nejméně 32 znaků |
| `RM_ADMIN_USERNAME` | `admin` | Uživatelské jméno prvního administrátora |
| `RM_ADMIN_PASSWORD` | prázdná | Výchozí heslo; povinné pouze při vytvoření první databáze |
| `RM_ADMIN_DISPLAY_NAME` | `Administrátor` | Zobrazované jméno prvního administrátora |
| `RM_DATABASE_PATH` | `data/rm.db`, v Dockeru `/data/rm.db` | Cesta k SQLite databázi |
| `RM_ATTACHMENT_DIR` | `data/attachments`, v Dockeru `/data/attachments` | Úložiště snímků obrazovky |
| `RM_SECURE_COOKIES` | `false` | `true` nastavte při provozu přes HTTPS |
| `RM_SESSION_HOURS` | `8` | Platnost přihlášení v hodinách |
| `RM_MAX_UPLOAD_BYTES` | `5242880` | Maximální velikost jedné přílohy v bajtech |

Změna `RM_SECRET_KEY` odhlásí všechny uživatele.

## Data a uchování

Docker volume `rm_data` obsahuje SQLite databázi i nahrané přílohy. Verze a historické výsledky se aplikací nemažou; archivace pouze skryje scénář nebo skupinu z nových výběrů. Data tak zůstávají k dispozici i déle než požadované tři následující hlavní verze.

Exportovaná PDF aplikace neukládá. Zálohování databáze a import existující sady scénářů nejsou součástí této verze, podle zadání.

## Vývoj a kontroly

```bash
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
export RM_SECRET_KEY='test-secret-key-with-at-least-32-characters'
export RM_ADMIN_PASSWORD='initial-password'
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Testy a statická kontrola:

```bash
.venv/bin/python -m pytest
.venv/bin/ruff check .
```

Testy používají dočasnou SQLite databázi a pokrývají přihlášení, role, CSRF, testy zástupcem, helpdesk a blokry, souběžné přírůstkové verze, slepou dvojí kontrolu, delegaci, rozpory, přílohy, audit změn, archivaci, PDF, přehled po termínu, uzamčení verze, kontrast barev a používání designových tokenů.

## Mimo rozsah

Aplikace neeviduje samotné chyby, pouze odkazuje do helpdesku. Neposílá notifikace, neřídí schvalovací workflow, neověřuje produkci po nasazení, nezálohuje databázi a neimportuje existující scénáře.
