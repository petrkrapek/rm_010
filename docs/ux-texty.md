# Texty v rozhraní

Aplikaci používají testeři mezi jinou prací, administrátor a dohled. Text má říct, co se stalo a co dál, a nezdržovat.

## Slovník

Jedna věc má jeden název v aplikaci, v hláškách i v PDF reportu.

| Používáme | Dřív také | Poznámka |
|---|---|---|
| Přehled | Dashboard | Adresa `/dashboard` zůstala |
| Moje testy | Moje fronta | Adresa `/queue` zůstala |
| zástupce, zástupci | zástup, zástupy | |
| dvojí slepá kontrola | dvojí kontrola, dvojí slepá | „Jednoduchá“ je její opak |
| rozpor | rozpor dvojí kontroly | |
| předat test | ad hoc delegovat | |
| označení blokru | překvalifikace, klasifikace | |
| potvrdit výsledek | uložit, schválit výsledek | Schvaluje se jen nasazení |
| Stáhnout PDF report | Export PDF, Exportovat, PDF | |
| Skupiny | Skupiny a matice | |
| blokr, helpdesk, scénář, přírůstková verze | | Zavedené pojmy, neměnit |

Stavy testu: úspěšný, neúspěšný, nelze otestovat, neprovedený, rozpor. Stavy verze: otevřená, nasazená, zamítnutá, stažená.

## Pravidla

- **Tlačítko je sloveso s předmětem.** „Založit hlavní verzi“, ne „Uložit“ nebo „Odeslat“. Stejné slovo použije i hláška po dokončení.
- **Chyba řekne, co se stalo a jak to napravit.** Neomlouvá se a neukazuje interní text výjimky (`error_text` v `app/wording.py`).
- **Prázdný stav řekne, proč je prázdno a co ho naplní.** Kdo to může udělat, dostane tlačítko.
- **Potvrzení popíše důsledek.** Pokud krok nejde vrátit, je to v textu.
- **Vykání, bez „prosím“ a vykřičníků.** Velké písmeno jen na začátku.
- **Počty se skloňují** přes `counted()`: 1 test, 2 testy, 5 testů.

## Příklady

| Místo | Dřív | Teď |
|---|---|---|
| Přehled, nadpis | Dashboard aktuální verze | Nasazení brání 1 blokr |
| Chybí odkaz | U neúspěšného testu je povinný platný HTTP(S) odkaz na požadavek v helpdesku. | U neúspěšného testu chybí platný odkaz na požadavek v helpdesku. Vložte celou adresu včetně https://. |
| Vypršelý formulář | Neplatný nebo chybějící CSRF token | Platnost stránky vypršela. Formulář se neodeslal. Vraťte se o krok zpět, obnovte stránku a odešlete ho znovu. |
| Neplatné číslo v poli | invalid literal for int() with base 10 | Formulář obsahuje neplatnou hodnotu. Zkontrolujte vyplněná pole a odešlete ho znovu. |
| Zamítnutí verze, hláška | Stav verze byl změněn. Nasazená verze je uzamčená. | Verze je zamítnutá a uzamčená. |
| Prázdné Moje testy | Žádné čekající testy | Teď na vás nečeká žádný test. Nové se objeví, až administrátor založí další verzi. |
| Historie blokru | None → 1 | Z „podle výsledku testu“ na „je blokr“ |
| Chyba 403 | 403. K této akci nemáte oprávnění. | Sem nemáte přístup. Vaše role tuto stránku nebo akci nepovoluje. Pokud ji potřebujete, požádejte administrátora o změnu role. |
