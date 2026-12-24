# Designový systém Release Manageru

Zdroj pravdy je kód: tokeny a styly v [`app/static/app.css`](../app/static/app.css), komponenty v [`app/templates/_ui.html`](../app/templates/_ui.html). Tento dokument vysvětluje, proč vypadají, jak vypadají, a jak je používat. Pravidla pro texty jsou v [`ux-texty.md`](ux-texty.md).

## Zásady

1. **Barva znamená stav testu.** Tlačítka, odkazy a navigace jsou inkoustové. Zelená, červená, fialová a okrová patří jen výsledkům a hláškám o nich. Jediná další barva je modrý obrys fokusu.
2. **Přehled nejdřív odpoví, potom dokládá.** Pás nahoře řekne, co brání nasazení, a změní barvu podle stavu verze. Matice pod ním ukáže, z čeho to plyne.
3. **Číslo verze je razítko šarže.** Písmo Handjet vychází z tisku šarží na obaly. Používá se jen pro čísla verzí, nikdy pro text.
4. **Barva nikdy není sama.** Každý stav má i ikonu a slovo.
5. **Nevratný krok se potvrzuje** a dialog řekne, co se stane.

## Audit výchozího stavu

Měřeno na commitu `84f6e4d`, před úpravou.

| Oblast | Nález | Stav po úpravě |
|---|---|---|
| Barvy | 35 barev zapsaných přímo v pravidlech, 21 různých hex hodnot mimo tokeny | 0, hlídá test |
| Velikosti písma | 10 různých velikostí bez stupnice | 5 stupňů + 4 velikosti razítka |
| Tučnost | 5 hodnot (400, 500, 650, 700, 750) | 2 (400, 650) |
| Rozestupy | 19 různých hodnot v px včetně 5, 7, 9, 11, 13 a 17 | 7 kroků stupnice |
| Zaoblení | `--radius` použit jednou, jinak 8px a 999px přímo | 2 tokeny podle velikosti prvku |
| Názvy | Stav testu jednou jako štítek, jinde jako prostý text | Jedna komponenta `test_state` |
| Komponenty | HTML štítků, formulářů a tokenu CSRF opakované v 11 šablonách | Makra v `_ui.html` |
| Navigace | Aktivní stránka nebyla vyznačená | `aria-current` a podtržení |

Nálezy, které se týkaly chování:

- Formulář výsledku měl předvybraný „Úspěšný“. Nepozorné odeslání zapsalo úspěšný test. Teď není vybráno nic.
- Archivace, odebrání scénáře i zamítnutí verze proběhly na jedno kliknutí. Teď se potvrzují.
- Odkaz do helpdesku se vyžadoval až po odeslání a rozepsaná poznámka se ztratila. Teď pole hlídá i prohlížeč.

## Tokeny

| Skupina | Tokeny | Použití |
|---|---|---|
| Neutrální | `--ink`, `--ink-hover`, `--muted`, `--line`, `--line-strong`, `--paper`, `--surface` | Text, ovládací prvky, linky, plochy |
| Stavy | `--success`, `--failed`, `--untestable`, `--conflict` a jejich `-bg` | Jen výsledky testů, hlášky a pás |
| Fokus | `--focus` | Obrys při ovládání klávesnicí |
| Písmo | `--font` (Atkinson Hyperlegible Next), `--font-lot` (Handjet, jen číslice) | |
| Velikosti | `--text-s` 14, `--text-m` 16, `--text-l` 20, `--text-xl` 30, `--text-2xl` 40 px | Popisky, text, H2, H1, nadpis pásu |
| Rozestupy | `--space-1` až `--space-7`: 4, 8, 12, 16, 24, 32, 48 px | |
| Tvary | `--radius-s` 3 px (štítky), `--radius-m` 6 px (ovládací prvky a plochy) | |

Všechny dvojice textu a pozadí mají kontrast nejméně 4,5 : 1 (WCAG AA). Hlídá to `tests/test_design_system.py`. PDF report má stejné neutrální barvy zapsané v `app/pdf.py`; při změně tokenů upravte i je.

## Komponenty

Šablona, která rozšiřuje `base.html`, má makra dostupná jako `ui`.

### `ui.test_state(status, blocker, late)`

Stav testu. Jediný prvek, který smí použít stavové barvy uvnitř tabulky nebo textu.

| Stav | Vzhled | Kdy |
|---|---|---|
| `success` | světle zelená, fajfka | Test uspěl |
| `failed` | světle červená, křížek | Test neuspěl, nasazení nebrání |
| `failed` + `blocker` | plná červená | Blokr. Nejsilnější prvek v tabulce, protože brání nasazení |
| `untestable` | fialová, přeškrtnutý kruh | Test nešlo provést |
| `conflict` | okrová, ≠ | Dva výsledky slepé kontroly se liší |
| `pending` | obrys, prázdný kruh | Nikdo ještě netestoval |
| `pending` + `late` | čárkovaný okrový obrys, hodiny | Po termínu |

Dejte `state.status` vždy ze služby `get_scope_state`. U dvojí slepé kontroly vrací „neprovedený“, dokud nepotvrdí oba, takže štítek nic neprozradí.

### `ui.lot(number, size, decorative)`

Číslo verze. Velikosti `s` (řádek tabulky), `m` (hlavička), `l` (nadpis stránky), `xl` (pás). Pokud číslo zazní i v nadpisu, nastavte `decorative=True`, aby ho čtečka nečetla dvakrát.

### Pás přehledu (`.verdict`)

Barvu i text určuje `build_overview` v `app/overview.py`.

| Tón | Podmínka |
|---|---|
| `blocked` | Existuje nevyřešený blokr |
| `attention` | Bez blokru, ale je rozpor nebo test po termínu |
| `progress` | Zbývají testy v termínu |
| `done` | Vše hotové a bez blokru, nebo je verze nasazená |
| `closed` | Zamítnutá nebo stažená verze |

Blokr se považuje za vyřešený, jen když stejný scénář v pozdější verzi uspěl. Zamítnuté a stažené verze se nepočítají. Je to pravidlo pro zobrazení, o nasazení dál rozhoduje člověk.

### `ui.confirm(id, token, trigger, title, body, action, submit, keep, fields, trigger_class)`

Potvrzení nevratného kroku. Používá atribut `popover`, takže nepotřebuje JavaScript. Esc nebo kliknutí mimo dialog ho zavře a fokus začíná na bezpečné volbě.

| Dělejte | Nedělejte |
|---|---|
| Titulek jako otázka s názvem věci: „Zamítnout verzi 678?“ | „Opravdu chcete pokračovat?“ |
| Tlačítka pojmenujte výsledkem: „Zamítnout verzi“, „Ponechat otevřenou“ | „OK“, „Zrušit“ |
| Použijte pro kroky, které mění rozsah nebo nejdou vrátit | Pro běžné uložení |

### Tlačítka

| Třída | Kdy |
|---|---|
| `button` | Hlavní akce, na jedné ploše nejvýše jedna |
| `button button-secondary` | Vedlejší akce a návrat |
| `button button-quiet` | Spouštěč potvrzovacího dialogu |
| `button button-danger` | Jen uvnitř potvrzovacího dialogu |
| `button-small` | Doplněk pro řádek tabulky |
| `link` | Tlačítko, které vypadá jako odkaz |

### Formuláře

`ui.result_fields`, `ui.scenario_fields`, `ui.group_fields` a `ui.role_fields` drží stejná pole ve vytvoření i úpravě. Nápověda patří do `<small>` uvnitř `<label>`, aby ji čtečka přečetla s polem. Část `.when-failed` se zobrazí jen u neúspěšného výsledku; pravidla vždy kontroluje i server.

## Rozšiřování

- Novou barvu nebo velikost přidejte nejdřív jako token. Test odmítne hodnotu zapsanou přímo v pravidle.
- Atribut `style` nefunguje, blokuje ho Content Security Policy.
- Stav testu nikdy nepište jako prostý text, použijte `ui.test_state`.
- Zkontrolujte šířku 390 px. Tabulky se posouvají uvnitř `.table-wrap`, stránka se do strany posouvat nesmí.

## Licence písem

Atkinson Hyperlegible Next (Braille Institute) a Handjet (Rosetta, Brno) jsou pod SIL Open Font License 1.1. Texty licencí jsou v `app/static/fonts/`. Handjet je zúžený na číslice 0–9 a jeden řez.
