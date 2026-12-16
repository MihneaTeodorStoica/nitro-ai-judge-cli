---
title: Terminalul și tastatura
description: Explorează Nitro AI Judge din tastatură, citește enunțurile salvate local sau folosește shell-ul interactiv și completarea automată.
head:
  - tag: meta
    attrs: {property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png'}
  - tag: meta
    attrs: {name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png'}
---

Alege `naij tui` pentru a naviga din tastatură pe tot ecranul. Rulează doar `naij` dacă preferi o linie de comandă care îți reține selecția. Le ai pe ambele după [instalarea obișnuită](/nitro-ai-judge-cli/ro/install/). Numai Play are nevoie de containere.

## Deschide o problemă fără să trimiți nimic

```sh
naij tui
```

1. Închide mesajul de bun venit de la prima pornire dacă acoperă lista. Conține legături către proiect și pagina pentru raportarea problemelor. Setează `NAIJ_NO_GREETING=1` ca să nu apară.
2. Dacă apare **Sign in to Nitro Judge**, introdu numele de utilizator, apasă `Enter`, scrie parola și apasă din nou `Enter`. Poți rula și `naij login` înainte să deschizi interfața.
3. În lista de concursuri, apasă `/` și scrie o parte din nume. Cu `Up` sau `Down` evidențiezi un rezultat. Apasă `Enter` ca să închei filtrarea, apoi din nou `Enter` ca să deschizi concursul.
4. Alege o problemă cu `j` sau `k` și apasă `Enter`. Prima problemă are numărul 1. Citește enunțul din **Overview**, apoi apasă `2` pentru a vedea fișierele disponibile în **Data**. Apasă `?` pentru scurtăturile pe care le poți folosi aici.

![Trei panouri cu lista de concursuri, problemele numerotate și enunțul unei probleme în Overview.](/nitro-ai-judge-cli/media/tui-overview.png)

[Urmărește demonstrația din tastatură (GIF)](/nitro-ai-judge-cli/media/tui-keyboard.gif) sau urmează pașii de mai sus. Ambele capturi folosesc date fictive, fără conexiune la platformă. Demonstrația arată cum filtrezi o listă, deschizi Data și afișezi ajutorul. [Cum realizăm capturile](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/docs/assets/README.md).

**Vezi un singur panou?** De la 100 de coloane în sus încap toate cele trei panouri. Între 60 și 99 de coloane, folosește `Tab` și `Shift+Tab` ca să treci de la concursuri la probleme și la detalii. Sub 60 de coloane sau 20 de rânduri, mărește terminalul până dispare mesajul de redimensionare.

## Scurtături de tastatură

| În interfața principală | Acțiune |
| --- | --- |
| `j` / `k` sau `Down` / `Up` | Cobori sau urci. |
| `Enter` / `Esc` | Deschizi elementul evidențiat sau revii. |
| `h` / `l` sau `Left` / `Right` | Treci între panouri și filele problemei. |
| `Tab` / `Shift+Tab` | Treci la panoul următor sau anterior. În Submissions, treci de la listă la detaliile pe care le poți derula și invers. |
| `1` / `2` / `3` / `4` | Deschizi Overview, Data, Submissions sau Play. |
| `/` | Filtrezi lista activă de concursuri, probleme sau trimiteri. |
| `r` | Actualizezi conținutul afișat. |
| `?` | Deschizi ajutorul pentru ecranul curent. Îl închizi cu `?` sau `Esc`. |
| `q` sau `Ctrl+D` | Ieși din aplicație. |

| Unde | Taste și acțiuni |
| --- | --- |
| Filtrul listei | Cu `Up` / `Down` evidențiezi rezultate. `Right` completează textul. `Enter` acceptă filtrul. `Esc` restabilește filtrul și poziția anterioară. |
| Overview | `/` caută local în enunț. Cu `F3` / `Shift+F3` treci la rezultatul următor sau anterior. Cu `Enter` revii la text. `Esc` restabilește afișarea inițială. |
| Acțiunile problemei | `d` deschide formularul de descărcare. `s` deschide formularul de trimitere. `p` deschide meniul Play. |
| Submissions | Cu `f` sau cu butonul pentru selecția finală marchezi sau demarchezi soluția după confirmare. Interfața cere și afișează doar trimiterile tale. |
| Play | `c` anulează operația afișată. Cu `g` pornești sau întrerupi urmărirea jurnalului. Se păstrează ultimele 2.000 de linii. Când ieși din Play, fluxul se închide. Acțiunile distructive cer confirmare. |
| Formulare | Cu `Tab` / `Shift+Tab` treci între câmpuri. Cu `Space` bifezi sau debifezi o opțiune. Cu `Enter` avansezi sau execuți acțiunea. `Esc` anulează. |
| Căi de fișiere | `~` reprezintă directorul personal. La sfârșitul câmpului, `Right` acceptă sugestia de cale afișată. `Tab` trece în continuare la câmpul următor. |
| Confirmare | `y` confirmă. `n` sau `Esc` anulează. |

**Formularul trimite soluția la evaluator.** Îl poți deschide și cu butonul **New submission**. Verifică problema și fișierele înainte să alegi **Submit** sau să apeși `Enter` în câmpul pentru notă. Cu **Cancel** ieși fără să trimiți. Vezi [Datele problemei și rezultatele](/nitro-ai-judge-cli/ro/contest/) pentru cerințele fișierelor și [Play](/nitro-ai-judge-cli/ro/play/) pentru operațiile asupra spațiului de lucru.

Poți folosi și mouse-ul pentru a selecta elemente, a schimba filele sau a activa câmpurile. Derulezi cu rotița. Ține apăsat `Shift` în timp ce tragi cu mouse-ul ca să selectezi text din terminal. Poți face totul și fără mouse.

## Citește un enunț salvat local

Înainte să se conecteze, interfața afișează concursurile, problemele și trimiterile din memoria cache. Salvează enunțurile pe măsură ce le deschizi. Dacă o cerere eșuează, conținutul salvat rămâne vizibil, iar în partea de jos apare un mesaj cu pașii de urmat.

Pentru a evita complet conexiunea și autentificarea, folosește selecția salvată din linia de comandă:

```sh
naij cache status
naij ls --offline
naij show --offline
```

`ls` afișează nivelul următor. `show` deschide cel mai specific element selectat. Datele din cache sunt marcate, dar nu poți ști dacă mai sunt actuale. Dacă lipsește ceva, reconectează-te și deschide elementul o dată. Pentru a elimina date vechi, folosește `naij cache clear tasks`. Poți înlocui `tasks` cu `contests`, `submissions` sau `all`. Fără categorie, comanda golește tot cache-ul, nu și datele de autentificare sau selecția.

Dacă sesiunea expiră, interfața încearcă o dată să reînnoiască tokenul de acces și cookie-ul site-ului, apoi repetă cererea o singură dată. Dacă nu reușește, autentifică-te din nou când ți se cere. Un răspuns `403` după reînnoire înseamnă acces refuzat. Verifică permisiunile în loc să te autentifici în mod repetat. [Depanare](/nitro-ai-judge-cli/ro/troubleshooting/).

## Lucrează în shell-ul interactiv

Pornește `naij` fără subcomandă. Introdu liniile de mai jos **în shell-ul său** și înlocuiește concursul din exemplu cu al tău:

```text
use algolymp/algolymp-preojia-ix-x
ls
use 1
show
pwd
..
q
```

Aici `ls` afișează problemele, `show` arată prima problemă, iar `..` te întoarce la concurs. Selecția rămâne salvată după ce ieși. Comenzile obișnuite funcționează fără prefixul `naij`. Argumentele explicite au prioritate față de selecția salvată doar pentru comanda curentă. Vezi [Selecții și JSON](/nitro-ai-judge-cli/ro/automation/).

- Scrie doar identificatorul unui concurs, al unei probleme sau al unei trimiteri, folosind completarea automată, ca să selectezi acel element. Un număr alege o poziție din lista curentă. După ce alegi o trimitere, verifică `pwd`: un ID scurt identic cu numărul are prioritate față de poziție.
- `cd` înseamnă `use`. Cu `cd ..`, `..`, `back` sau `unselect` urci un nivel. `pwd` afișează selecția completă. `l` înseamnă `ls`.
- `help`, `h` și `?` afișează ajutorul. Adaugă o comandă pentru detalii, de exemplu `h download-data`. Aceste prescurtări funcționează numai în shell-ul interactiv, nu direct după `naij`.
- `Tab` completează cuvântul curent. Apasă de două ori dacă există mai multe variante. Cu GNU Readline poți trece înainte și înapoi prin variante cu `Tab` / `Shift+Tab`.
- `Up` / `Down` sau `Ctrl+P` / `Ctrl+N` parcurg istoricul. `Ctrl+R` caută în istoric. `Ctrl+L` curăță ecranul.
- Cu GNU Readline sau libedit, folosește `Home` / `End` sau `Ctrl+A` / `Ctrl+E` pentru capetele liniei, `Ctrl+Left` / `Ctrl+Right` pentru deplasarea între cuvinte și `Ctrl+W`, `Ctrl+U` sau `Ctrl+K` pentru a șterge un cuvânt ori o parte din linie.
- `Ctrl+C` anulează linia curentă. După o comandă nevalidă poți scrie alta. Cu `Ctrl+D`, `q`, `quit` sau `exit` ieși din shell.

## Activează completarea în shell-ul tău obișnuit

Rulează **o singură linie** dintre cele de mai jos în terminalul obișnuit, nu în `naij`. Fiecare încarcă scriptul generat pentru sesiunea curentă.

**zsh**, după `compinit`:

```sh
source <(naij completion zsh)
```

**Bash**:

```sh
source <(naij completion bash)
```

**fish**:

```sh
naij completion fish | source
```

**PowerShell**:

```powershell
naij completion powershell | Out-String | Invoke-Expression
```

Dacă vrei să citești mai întâi scriptul, rulează doar generatorul, de exemplu `naij completion bash`. Scriptul înregistrează `naij` și vechiul nume `nitro-cli`, dar apelează intern `naij`.

După `naij `, completarea nativă propune comenzi. Pe o linie goală din shell-ul interactiv propune doar elemente de la nivelul următor al selecției. Completarea nu diferențiază literele mici de cele mari, recunoaște `/` și sugerează identificatori, valori pentru opțiuni și căi. Tastează `-` dacă vrei să vezi opțiunile valide în locul elementelor.

Prima apăsare relevantă pe `Tab` poate aduce o listă lipsă: toate concursurile, problemele din concursul indicat sau selectat ori trimiterile tale cu evaluare parțială și completă pentru problema aleasă. O listă din cache, chiar și goală, împiedică o nouă cerere. Erorile de rețea și autentificare nu apar pe ecran. Autentifică-te sau reconectează-te și încearcă din nou `Tab`. Șterge categoria din cache doar dacă datele nu mai sunt de actualitate.
