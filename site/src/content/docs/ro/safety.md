---
title: Conturi și siguranță
description: Află ce șterge deconectarea, unde salvează naij datele de autentificare și ce pot citi celelalte notebookuri Play.
head:
  - tag: meta
    attrs: {property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png'}
  - tag: meta
    attrs: {name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png'}
---

Vrei să le arăți colegilor un concurs? Trimite identificatorul concursului, nu datele de autentificare, adresa notebookului sau o copie a directorului de configurare. Fiecare elev ar trebui să folosească propriul cont, propriul motor local și propriul spațiu de lucru.

## De unde m-am deconectat?

`naij login` salvează tokenurile Nitro de acces și de reînnoire. Când este posibil, CLI-ul reînnoiește tokenul de acces expirat. La instalare, autentificare și reînnoirea tokenului, datele de autentificare se pot sincroniza cu managerul Play prin API-ul său autentificat. Browserul poate cere separat autentificarea în **Nitro Contestant Cloud** înainte să deschidă JupyterLab.

| Acțiune | Ce se schimbă |
| --- | --- |
| `naij logout` | Șterge doar datele de autentificare ale CLI-ului. Copia managerului, selecția, datele din cache, istoricul și proiectele rămân. |
| **Disconnect Nitro** în panou | Șterge datele de autentificare Nitro salvate de manager. Nu te deconectează din CLI și nu șterge fișiere. |
| Deconectarea din panoul LAN | Închide doar sesiunea din acel browser. Celelalte sesiuni și conexiunea Nitro a managerului rămân active. |
| `naij play manager sync-credentials` | Retrimite managerului datele de autentificare salvate de CLI. Folosește comanda pentru reconectare, nu pentru deconectare. |

Ca să elimini ambele conexiuni Nitro salvate, alege **Disconnect Nitro** și rulează `naij logout`. Închide și sesiunile separate din browser. Niciuna dintre acțiuni nu șterge datele de autentificare Google. Pentru a șterge selecția salvată, folosește `naij use --clear`. Pentru a elimina datele Judge din cache, folosește `naij cache clear all`. Niciuna dintre comenzi nu șterge istoricul terminalului interactiv.

## Rulează doar cod de încredere în toate notebookurile

Managerul controlează containerele prin socketul motorului local. Folosește o imagine de manager de încredere și păstrează adresa locală implicită. Pentru [acces prin LAN](/nitro-ai-judge-cli/ro/play/), folosește TLS și tokenul separat al panoului. Panoul verifică gazda și originea cererilor, protejează acțiunile din browser împotriva cererilor falsificate și limitează încercările de autentificare prin LAN. Nu pune date de autentificare în adrese URL și nu distribui tokenul CLI.

**Orice notebook Play poate citi, înlocui sau șterge datele de autentificare Google comune**, chiar și un notebook de concurs fără opțiunea Colab. Rulează doar cod în care ai încredere. Play montează volumul `naij-play-colab-account` în `/home/jovyan/.config/jupyterlab-colab` în notebookuri, nu și în serviciile proxy. Volumul este gol la început și nu importă datele de autentificare de pe calculator. Fișierele proiectului, resursele de calcul alocate la distanță și istoricul sincronizărilor rămân separate pentru fiecare spațiu de lucru. Schimbarea opțiunii `--state-dir` nu izolează volumele motorului.

Verifică regulamentul concursului înainte să folosești [Colab](/nitro-ai-judge-cli/ro/colab/). Fișierele alese pot ajunge la Google, iar modificările de la distanță pot suprascrie fișiere locale. Fă o copie de siguranță și eliberează resursele de calcul la distanță înainte să oprești Play. Oprirea unui container nu garantează că facturarea se oprește.

Ștergerea unui proiect **nu** elimină datele de autentificare comune. Pentru a le șterge din **toate** notebookurile de pe acest motor:

1. Salvează fișierele, eliberează resursele de calcul la distanță și identifică spațiile de lucru afectate cu `naij play ls`.
2. Pentru fiecare, înlocuiește `ORG/COMP` cu identificatorul său și rulează `naij play delete-container ORG/COMP`. Fișierele proiectului rămân. Simpla oprire nu detașează un volum.
3. `naij` nu are o comandă pentru ștergerea volumului comun de autentificare. Din motorul de containere, elimină **doar** `naij-play-colab-account`. Următorul notebook va primi un volum nou, gol.

## Protejează fișierele locale

Directorul implicit este `~/.naij/`. Pe sistemele cu permisiuni Unix, directorul este privat (`0700`), iar fișierele de autentificare, context și istoric sunt accesibile doar proprietarului (`0600`). Nu le include în depozite de cod, notebookuri sau atașamente trimise pentru asistență.

| Cale în `~/.naij/` | Conținut |
| --- | --- |
| `state.json` | Datele de autentificare ale CLI-ului |
| `context.json`, `history` | Selecția salvată și istoricul terminalului interactiv |
| `play-manager/manager.json`, `play-manager/compose.json` | Adresa, imaginea și configurația generată a managerului |
| `play-manager/cli-api-token` | Tokenul privat de acces al CLI-ului (`0600`) |
| `play-manager/dashboard-login-token` | Tokenul separat al panoului LAN (`0600`, doar în modul LAN) |
| `contestant-cloud/` | Sursă de migrare pentru mediile 2.x, folosită doar pentru citire |

Managerul păstrează propriile date de autentificare, istoricul operațiilor și informațiile despre proiecte în volumul privat SQLite `naij-play-manager-state`. Acesta nu este volumul notebookului. [Dezinstalarea managerului](/nitro-ai-judge-cli/ro/play/) nu îl șterge.

CLI-ul scrie datele private într-un fișier temporar din același director, le sincronizează pe disc și înlocuiește atomic fișierul vechi. Dacă nu poate citi datele de autentificare, lasă fișierul intact. Mută fișierul indicat într-un loc privat, ca rezervă, apoi rulează `naij login`. Dacă fișierul de context este corupt, CLI-ul îl ignoră și afișează un avertisment. Resetează-l cu `naij use --clear`.

## Treci de la o versiune veche

- Folosește `naij` în scripturi noi. Până la 4.0.0, executabilul învechit `nitro-cli` apelează același program. Completările generate înregistrează ambele nume. Nu există un pachet Python de import cu numele vechi.
- Ordinea de prioritate pentru directorul de stare este `--state-dir`, `NAIJ_STATE_DIR`, `NITRO_STATE_DIR`, apoi `~/.naij/`. De exemplu, `naij --state-dir /private/path login` alege directorul pentru acea comandă. Folosește același director la comenzile următoare.
- Cu setările implicite, dacă există doar `~/.nitro-cli/`, CLI-ul îl redenumește în `~/.naij/`. Dacă există ambele, folosește directorul nou, nu îl modifică pe cel vechi și afișează un avertisment o dată pe proces. Dacă redenumirea eșuează, folosește calea veche pentru acea rulare și afișează instrucțiuni de migrare manuală. Setarea oricăreia dintre variabilele pentru directorul de stare dezactivează migrarea automată.
- Înlocuiește `NITRO_API_BASE_URL` și `NITRO_SUBMISSION_PROXY` cu `NAIJ_API_BASE_URL` și `NAIJ_SUBMISSION_PROXY`. Numele vechi au prioritate mai mică în 3.x. Vezi [ordinea setărilor pentru server și proxy](/nitro-ai-judge-cli/ro/automation/).
- Înlocuiește `naij play up ORG/COMP` cu `naij play ORG/COMP` și `naij play down ORG/COMP` cu `naij play delete-container ORG/COMP`. Formele vechi sunt păstrate doar pentru compatibilitate. Opțiunile `--port`, `--proxy-port` și `--bind` nu se mai aplică fiecărui concurs. Setează `--bind` și `--port` la `naij play manager install`. Păstrează volumele vechi până se încheie [migrarea Play](/nitro-ai-judge-cli/ro/play/).

## Raportează în privat o problemă de securitate

Doar cea mai recentă versiune primește remedieri de securitate. [Trimite un raport privat de vulnerabilitate](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/security/advisories/new), nu deschide o sesizare publică. Include versiunea afectată, pașii de reproducere, impactul și eventualele măsuri de reducere a riscului. Omite datele reale de autentificare și informațiile personale. Consultă [politica de securitate](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/SECURITY.md).
