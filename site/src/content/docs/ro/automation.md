---
title: Selecții și JSON
description: Folosește naij în scripturi, deosebește numerele problemelor de ID-uri, citește rezultatele JSON și configurează un API sau un proxy de încredere.
head:
  - tag: meta
    attrs: {property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png'}
  - tag: meta
    attrs: {name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png'}
---

Salvează selecția când lucrezi toată după-amiaza la aceeași problemă. Într-un script, precizează concursul și problema. Astfel, dacă schimbi selecția în [shell-ul interactiv](/nitro-ai-judge-cli/ro/terminal/), scriptul va folosi în continuare problema corectă. Începe cu [instalarea și autentificarea](/nitro-ai-judge-cli/ro/install/).

## Alege la ce se aplică o comandă

Înlocuiește concursul din exemplu cu unul la care ai acces. Cele două variante afișează aceeași problemă:

```sh
naij task algolymp/algolymp-preojia-ix-x 1
naij task algolymp algolymp-preojia-ix-x 1
```

Argumentele explicite au prioritate doar pentru comanda curentă. Nu modifică selecția salvată. Pentru `use`, scrie concursul în forma `ORG/COMP`, cu bara oblică:

```sh
naij use algolymp/algolymp-preojia-ix-x
naij ls
naij use 1
naij use
naij show
```

`naij use` fără argumente afișează selecția. Poți salva ambele niveluri cu `naij use algolymp/algolymp-preojia-ix-x 1`. Dacă schimbi concursul, se deselectează problema și trimiterea. Dacă schimbi problema, se deselectează trimiterea. `naij use --clear` șterge selecția.

| Selecția salvată | Ce listează `naij ls` | Ce afișează `naij show` |
| --- | --- | --- |
| Nimic | Concursurile promovate | Alege mai întâi un concurs |
| Concurs | Problemele concursului | Concursul |
| Problemă | Trimiterile tale | Problema |
| Trimitere selectată în shell | Trimiterile pentru acea problemă | Trimiterea selectată |

Dacă ai ales un concurs, `naij tasks` și `naij play` îl pot folosi direct. Dacă ai ales și problema, poți omite ambele argumente în `naij task`, `naij download-data -d data` și `naij submissions -m both`. Chiar și `submit` și comenzile pentru soluția finală pot folosi selecția salvată. Verifică `naij use` înainte de orice [trimitere la evaluare](/nitro-ai-judge-cli/ro/contest/). Dacă selecția nu mai este valabilă, repetă `naij use ORG/COMP TASK` cu numărul actual al problemei.

## Obține rezultate pentru scripturi

Adaugă `--json` după o comandă compatibilă, nu înainte:

```sh
naij tasks algolymp/algolymp-preojia-ix-x --json
naij use --json
naij ls --offline --json
naij submissions algolymp/algolymp-preojia-ix-x 1 -m both --json
```

Exemplul cu `--offline` are nevoie de o listă salvată în cache pentru selecția curentă. Fiecare comandă reușită scrie **un singur document JSON** la ieșirea standard. Iată o listă fictivă de probleme, cu doar câmpurile obligatorii:

```json
{
  "schema_version": 1,
  "kind": "tasks",
  "cached": false,
  "data": [{"id": 73, "number": 1}]
}
```

- Verifică `schema_version` și `kind` înainte să citești `data`. Pentru `ls` și `show`, `kind` indică tipul rezultatului, de exemplu `tasks` sau `submission`, nu numele comenzii.
- `cached: true` indică un rezultat citit fără conexiune la platformă. Nu îl considera un punctaj actualizat.
- `data` este un tablou pentru liste și un obiect pentru detalii sau selecția curentă. Selecția conține `contest`, `task` și `submission`. Un nivel neselectat are valoarea `null`.
- Prima problemă are `number: 1`. Câmpul `id` folosit de server poate fi un alt număr întreg sau un șir de caractere. Folosește `id` pentru `submission --task-id`. Trimiterile includ câmpul `mode`: `partial` sau `complete`. Păstrează modul împreună cu ID-ul când compari punctaje.
- Ignoră câmpurile necunoscute adăugate de server. Găsești câmpurile obligatorii pentru fiecare tip în [schema JSON a interfeței de comandă](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/docs/json-output.schema.json).

### Citește numerele problemelor în Python

Exemplul apelează `naij` din `PATH`. Lasă mesajele de diagnostic la ieșirea de eroare standard și verifică mai întâi codul de ieșire. Pentru fiecare problemă afișează numărul din listă și ID-ul folosit de server.

```python
import json
import subprocess

result = subprocess.run(
    ["naij", "tasks", "algolymp/algolymp-preojia-ix-x", "--json"],
    stdout=subprocess.PIPE,
    check=True,
)
report = json.loads(result.stdout)
if report["schema_version"] != 1 or report["kind"] != "tasks":
    raise ValueError((report["schema_version"], report["kind"]))
for task in report["data"]:
    print(task["number"], task["id"])
```

### Comenzi cu rezultate JSON

- Platforma Judge: `contests`, `tasks`, `task`, `submissions`, `submission`. Ca să aștepți rezultatul unei trimiteri existente, folosește `naij submission SUBMISSION_ID --wait --wait-timeout 300 --json`.
- Selecția locală: `use` fără argument de selecție și fără `--clear`, precum și `ls` și `show` cu sau fără `--offline`.
- Diagnostic: `doctor`.
- [Play](/nitro-ai-judge-cli/ro/play/): `play status`, `play ps`, `play ls`, `play operations` și `play manager status`. Ai nevoie de un manager configurat și accesibil. Citește câmpurile pentru spațiul de lucru, imagini și servicii în loc să extragi informația dintr-o linie de text.

```sh
naij play ls --json
naij play status algolymp/algolymp-preojia-ix-x --json
naij play operations --limit 10 --offset 0 --status failed --json
```

Istoricul operațiilor este un obiect împărțit în pagini. Citește `data.operations`, apoi transmite valoarea `data.next_offset` prin `--offset` până când devine `null`. Păstrează aceleași filtre: `--competition`, `--action` și `--status`. Vezi valorile permise cu `naij play operations --help`. [Specificația OpenAPI a managerului Play](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/docs/play-manager.openapi.json) descrie managerul, nu structura răspunsului CLI.

### Tratează erorile înainte să citești rezultatul

Avertismentele și progresul apar la ieșirea de eroare standard. O cerere JSON eșuată întoarce un cod diferit de zero, fără un document JSON parțial. La expirarea timpului de așteptare pentru evaluare primești `2`, iar la întreruperea așteptării, `130`. Reia așteptarea cu același ID, fără să trimiți din nou fișierele. **Excepție:** `naij doctor --json` poate întoarce un raport complet cu codul `1` dacă o verificare eșuează. Dacă ai primit un raport, citește `data.exit_status` și `data.guidance`.

`submit` și `download-data` nu produc această structură JSON. La trimiterea directă, fișierele se transmit în blocuri, într-o cerere multipart care poate fi retrimisă la nevoie. Descărcările folosesc spațiu pe disc. Limita de 32 MiB în memorie se aplică răspunsurilor JSON și HTML, nu fluxurilor de date brute descărcate.

## Configurează API-ul și directorul de stare

Opțiunile globale precedă comanda. Folosește numai adrese de încredere: autentificarea sau comenzile care cer acces pot trimite date de autentificare la acea adresă. Exemplele echivalente de mai jos presupun că ai un serviciu local de încredere pe portul 8080:

```sh
naij --api-url http://127.0.0.1:8080 tasks algolymp/algolymp-preojia-ix-x
NAIJ_API_BASE_URL=http://127.0.0.1:8080 naij tasks algolymp/algolymp-preojia-ix-x
```

Se folosește prima valoare nevidă, de la stânga la dreapta:

| Setare | Prioritate |
| --- | --- |
| Adresa API-ului | `--api-url` → `NAIJ_API_BASE_URL` → `NITRO_API_BASE_URL` → `PROXY_URL` → `https://judge.nitro-ai.org/api` |
| Proxy pentru trimiteri | `--submission-proxy` → `NAIJ_SUBMISSION_PROXY` → `NITRO_SUBMISSION_PROXY` → automat dacă `PROXY_URL` a furnizat adresa API-ului → dezactivat |
| Director de stare | `--state-dir` → `NAIJ_STATE_DIR` → `NITRO_STATE_DIR` → `~/.naij` |

Numele `NITRO_*` sunt păstrate pentru compatibilitate. Pentru variabilele de mediu care activează proxy-ul, `1`, `true`, `yes` și `on` înseamnă activat. Dacă schimbi directorul de stare, schimbi datele de autentificare, selecția și cache-ul pe care le citește CLI-ul. Nu izolezi motorul de containere. Verifică setările active și sursele lor cu `naij doctor --json`. Vezi [Date locale și siguranță](/nitro-ai-judge-cli/ro/safety/).

## Folosește un proxy Contestant Cloud pentru trimiteri

Activează această opțiune doar pentru un concurs care folosește un proxy. Opțiunea alege metoda de trimitere, nu și adresa. Dacă `PROXY_URL` furnizează adresa API-ului, proxy-ul se activează automat, cu excepția cazului în care o setare cu prioritate mai mare îl dezactivează. Dacă folosești `--api-url`, adaugă `--submission-proxy` sau setează `NAIJ_SUBMISSION_PROXY=1`.

Dacă proxy-ul cere autentificare în notebook, înlocuiește `PROXY` și `NOTEBOOK_BASE` cu perechea de adrese de încredere a spațiului tău de lucru. Folosește HTTPS sau, pentru Play local, aceeași adresă de buclă locală. Adresele gestionate de Play trebuie să aparțină aceluiași concurs și să aibă aceeași origine. Această autentificare este separată de deschiderea notebookului în browser:

```sh
naij --api-url PROXY --submission-proxy login --jupyter-url NOTEBOOK_BASE
```

:::caution
Exemplele următoare **trimit o soluție la evaluare**. Rulează doar unul și numai dacă ai permisiunea. Verifică mai întâi problema salvată și prezența ambelor fișiere în spațiul de lucru al notebookului. Pentru un proxy asociat notebookului, căile sunt relative la acel spațiu de lucru, nu la directorul de pe laptop.
:::

```sh
PROXY_URL=PROXY naij submit -o submission.csv -s solution.py
naij --api-url PROXY --submission-proxy submit -o submission.csv -s solution.py
```

Proxy-ul cere atât `--output`, cât și `--source`. Dacă nu ai primit confirmarea completă, verifică `naij submissions` înainte să încerci din nou. Dacă problema cere o verificare preliminară, folosește notebookul concursului sau proxy-ul configurat, nu trimiterea directă.
