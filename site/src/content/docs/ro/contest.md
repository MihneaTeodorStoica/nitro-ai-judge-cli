---
title: Datele problemei și rezultatele
description: Alege o problemă de pe Nitro AI Judge, descarcă datele, trimite soluția când ai voie și verifică punctajul fără să trimiți de două ori.
head:
  - tag: meta
    attrs: {property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png'}
  - tag: meta
    attrs: {name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png'}
---

Vrei doar să te antrenezi? Poți citi enunțul, descărca fișierele la care ai acces și compara rezultatul tău cu exemplul. **Niciunul dintre acești pași nu trimite o soluție.** Ai nevoie de [naij și de autentificare pe Nitro](/nitro-ai-judge-cli/ro/install/), dar nu și de un motor de containere.

## Găsește prima problemă

```sh
naij contests --all
naij tasks algolymp/algolymp-preojia-ix-x
naij task algolymp/algolymp-preojia-ix-x 1
```

Înlocuiește `algolymp/algolymp-preojia-ix-x` cu un concurs la care ai acces. `tasks` afișează lista de probleme, iar `task` deschide un enunț. Prima problemă are numărul **1**, nu 0. În aceste două comenzi poți scrie concursul ca `ORG/COMP` sau `ORG COMP`.

Implicit, `naij contests` afișează concursurile promovate. `--all` le include și pe celelalte, iar `--all-pages` aduce toate paginile listei alese. Pentru o singură pagină, încearcă `naij contests --all --page 2 --page-size 20`.

Salvează concursul și problema ca să nu le repeți în comenzile următoare. Verifică selecția înainte să lucrezi cu fișierele:

```sh
naij use algolymp/algolymp-preojia-ix-x 1
naij show
naij download-data --list
```

`--list` afișează cheile și denumirile categoriilor disponibile, fără să descarce fișiere. Folosește opțiunea separat de celelalte opțiuni de descărcare. Dacă ai ales altă problemă, rulează `naij use ORG/COMP TASK` cu identificatorul concursului și numărul corect. [Cum funcționează selecția salvată](/nitro-ai-judge-cli/ro/automation/).

## Descarcă doar ce îți trebuie

Folosește cheile din lista afișată. O problemă poate avea categoriile `statement`, `train_data`, `test_data`, `sample_output`, `custom_archive` sau alte chei valide oferite de server. `naij` le reține pentru completarea automată.

```sh
naij download-data -c statement -o TASK.md
naij download-data -c train_data -c test_data -d data
naij download-data -c sample_output -d data
```

- Repetă `-c` (`--category`) pentru mai multe categorii. Omite opțiunea ca să descarci toate fișierele disponibile, de exemplu `naij download-data -d data`.
- Cu `-d` (`--out-dir`) alegi un director. Implicit, fișierele ajung în directorul curent. Pentru o singură categorie, poți indica direct calea fișierului cu `-o` (`--output`).
- Alege un director nou ca să eviți conflictele de nume. Adaugă `-f` (`--force`) doar dacă vrei să suprascrii fișierele existente. `naij` descarcă datele în fișiere temporare pe disc și înlocuiește atomic fiecare fișier de destinație.
- Pentru un fișier `.zip`, `naij` încearcă să extragă conținutul în același director și să șteargă arhiva. Dacă nu extrage fișierele, citește avertismentul. Arhiva rămâne pe disc.

Ca să citești enunțul pagină cu pagină sau să păstrezi o arhivă intactă, trimite **o singură** categorie la ieșirea standard:

```sh
naij download-data -c statement -o - | less
naij download-data -c test_data -o - > test_data.zip
```

`-o -` scrie octeții fără să extragă arhivele. Mesajele de diagnostic ajung la ieșirea de eroare standard. Pentru afișare directă într-un terminal interactiv ai nevoie de `--force`. Operatorul `>` din shell poate suprascrie un fișier chiar și fără `--force`. Alege un nume nou.

Pentru antrenament, te poți opri aici. Verifică dacă numele și ordinea coloanelor, precum și numărul de rânduri, corespund cerințelor. Pentru a lucra în JupyterLab, vezi [Reia un concurs](/nitro-ai-judge-cli/ro/replay/). Pornirea mediului Play nu îți trimite fișierele la evaluare.

## Verifică rezultatele existente

```sh
naij submissions -m both
naij submissions --mode partial --page 1 --page-size 10
naij submission 3a009d767bd5 -m partial
```

Înlocuiește ID-ul din exemplu cu al tău. Implicit, `submissions` afișează soluțiile tale. Cu `-a` (`--author`) filtrezi după autor, dacă ai permisiunea. Cu `-p` (`--page`) alegi pagina, iar cu `-n` (`--page-size`) stabilești câte rezultate să conțină. `-m` (`--mode`) acceptă `partial`, `complete` sau `both` (implicit pentru liste).

`submission` afișează **o singură** trimitere. Alege `-m partial` sau `-m complete` pentru evaluarea parțială sau completă. `both` se aplică doar listelor. Verifică `State`, `Partial Score` și, dacă apare, `Complete Score`. De exemplu, `In Queue` nu înseamnă zero puncte. Dacă evaluatorul afișează punctaje și metrici pe subprobleme, compară-le ca să afli unde ai pierdut puncte.

Dacă ID-ul scurt se potrivește cu mai multe trimiteri, folosește ID-ul complet. Dacă nu găsești trimiterea direct, selectează din nou problema sau precizează toate detaliile:

```sh
naij submission SUBMISSION_ID --org ORG --comp COMP --task-id TASK_ID -m complete
```

Aici `TASK_ID` este câmpul `id` folosit de server, din `naij tasks --json`, nu numărul `number` din lista de probleme.

## Trimite o soluție la evaluare

:::caution
`submit` trimite fișierele la evaluator și poate consuma o încercare. Verifică regulamentul, termenul limită, numărul de încercări rămase și selecția din `naij use`. Nu rula exemplul doar ca să verifici instalarea.
:::

```sh
naij submit -o submission.csv -s solution.py -n baseline -w --wait-timeout 180
```

- `-o` (`--output`) indică fișierul obligatoriu cu predicții. `-s` (`--source`) adaugă fișierul sursă. La trimiterea directă, sursa este opțională dacă regulamentul nu o cere. Prin [proxy-ul Contestant Cloud](/nitro-ai-judge-cli/ro/automation/) este obligatorie.
- `-n` (`--note`) adaugă o notă pentru această încercare. Aici nu indică dimensiunea paginii.
- Copiază `Submission ID`. Cu `-w` (`--wait`) aștepți rezultatul. `--wait-timeout` stabilește limita în secunde, implicit 180.

Dacă apeși `Ctrl+C` în timp ce aștepți sau expiră timpul de așteptare, evaluarea continuă pe server. **Reia așteptarea, nu trimite fișierele din nou.** Dacă s-a întrerupt conexiunea înainte să vezi ID-ul, verifică mai întâi `naij submissions`.

```sh
naij submission SUBMISSION_ID --wait --wait-timeout 300
```

## Alege soluția finală

Aceste comenzi modifică selecția finală pe platformă. Dacă regulamentul permite asta, înlocuiește `SUBMISSION_ID` cu ID-ul pe care l-ai verificat. Rulează **doar comanda de care ai nevoie**:

- Marchează soluția ca finală: `naij set-final SUBMISSION_ID`.
- Elimină marcajul: `naij unset-final SUBMISSION_ID`.

Verifică valoarea `Final` cu `naij submission SUBMISSION_ID`. Poți omite ID-ul în `submission`, `set-final` și `unset-final` dacă ți-ai selectat trimiterea în [shell-ul interactiv](/nitro-ai-judge-cli/ro/terminal/). Verifică mai întâi `naij use` ca să nu modifici altă trimitere.
