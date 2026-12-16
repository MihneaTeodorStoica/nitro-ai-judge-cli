---
title: Gestionează spațiile de lucru Play
description: Pornește și salvează un proiect, urmărește descărcarea imaginilor, reia o operație întreruptă și alege ce ștergi.
head:
  - tag: meta
    attrs: {property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png'}
  - tag: meta
    attrs: {name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png'}
---

Vrei să începi direct cu o problemă? Ghidul [Reia un concurs](/nitro-ai-judge-cli/ro/replay/) te ajută să deschizi primul notebook. Aici afli cum lucrezi la mai multe concursuri și cum revii la un proiect salvat.

## Configurează managerul

[Instalează naij](/nitro-ai-judge-cli/ro/install/) și pornește un motor local pentru containere Linux, cu Compose și un socket API local. Lasă spațiu pe disc pentru imagini și date. Play încearcă mai întâi Podman, apoi Docker și păstrează motorul ales la instalare. Nu acceptă conexiuni la distanță prin SSH sau TCP.

```bash
naij play manager install
naij play manager status
naij play manager open
```

Citește mesajul înainte să confirmi. Managerul are acces la socketul motorului, așa că folosește doar imagini de manager în care ai încredere. Containerele rulează pe același motor, nu pe un al doilea motor în interiorul managerului. Adresa implicită a panoului este `http://localhost:51123/nitro/`. Fiecare concurs are adrese stabile pentru notebook și pentru proxy-ul de trimitere a soluțiilor. Porturile proprii ale acestor servicii rămân private.

![Panoul Play cu un spațiu de lucru pornit, unul oprit și un concurs fără imagine locală.](/nitro-ai-judge-cli/media/play-manager.png)

*Exemplu offline cu concursuri fictive.* **Running**, **Future** și **Past** indică perioada concursului, nu ce rulează pe calculatorul tău. Concursurile fără date de calendar valide apar la **Schedule unavailable**. Verifică **Workspace** și **Health** ca să vezi dacă poți deschide notebookul. **Refresh** verifică din nou motorul și platforma Judge.

## Deschide un proiect și păstrează fișierele

Înlocuiește `ORG/COMP` în toate exemplele cu identificatorul scris cu litere mici din `naij contests --all`, de exemplu `algolymp/algolymp-preojia-ix-x`. Îl poți omite dacă ai [salvat deja selecția](/nitro-ai-judge-cli/ro/automation/). `naij play ORG/COMP` este forma scurtă pentru `naij play play ORG/COMP`.

```bash
naij play ORG/COMP --open
naij play status ORG/COMP
naij play ps ORG/COMP
naij play ls
```

Prima comandă creează sau pornește spațiul de lucru. `--open` deschide Jupyter după o pornire sau o recreare reușită. Altfel, folosește adresa afișată sau `naij play open ORG/COMP`. Dacă în browser apare **Nitro Contestant Cloud**, autentifică-te separat acolo. În JupyterLab, **Python 3** rulează local. Cu `status` vezi imaginile, dacă spațiul de lucru este pornit și dacă serviciile funcționează. `ps` afișează un rezumat, iar `ls` listează toate concursurile gestionate.

Salvează notebookurile și datele în `/home/jovyan`. Play păstrează acest director într-un volum separat de container. Fă o copie de siguranță a fișierelor importante. La repornire pierzi variabilele din memorie și modificările nesalvate. **Eliberează resursele de calcul din Colab înainte să oprești sau să înlocuiești notebookul.**

| Ce vrei să faci | Comanda |
| --- | --- |
| Să iei o pauză până decizi să reiei lucrul | `naij play stop ORG/COMP` |
| Să pornești containerele existente | `naij play start ORG/COMP` |
| Să repornești serviciile cu imaginile salvate | `naij play restart ORG/COMP` |
| Să înlocuiești containerele și să păstrezi spațiul de lucru | `naij play recreate ORG/COMP` |

## Alege imaginile și resursele de calcul

Poți descărca imaginile din timp cu `naij play pull ORG/COMP`. Pentru **fiecare serviciu în parte** (notebook și proxy), Play caută imaginea Nitro cu numele de forma `org_comp_service`. Dacă lipsește sau registrul refuză descărcarea, încearcă `org-comp-service`. Numai dacă ambele încercări eșuează din aceste motive, Play folosește pentru acel serviciu o [imagine de rezervă cu versiune fixă](https://github.com/MihneaTeodorStoica/contestant-jupyter-server). Erorile de rețea, erorile explicite de autentificare și depășirea limitei de cereri opresc descărcarea.

Notebookul de rezervă include PyTorch, scikit-learn, CatBoost, XGBoost și LightGBM. Poate să difere de mediul original al concursului. Un proxy de rezervă nu îți dă acces la date protejate și nu îți spune ce notebook ai. Doar versiunea actuală a notebookului local de rezervă oferă [Google Colab](/nitro-ai-judge-cli/ro/colab/). Nu poți forța această alegere.

- `--pull missing` refolosește imaginile locale valide, inclusiv imagini de rezervă mai vechi. `--pull never` cere o copie locală. `start` și `restart` păstrează imaginile salvate.
- Ca să cauți imagini noi și să înlocuiești containerele, salvează mai întâi, apoi rulează `naij play recreate ORG/COMP --pull always`. Opțiunile `--pull` se aplică și la `play` și `pull`.
- Play încearcă să folosească o placă video NVIDIA locală. Dacă nu o poate folosi, rulează pe procesor. La lansare sau recreare, `--gpu` impune folosirea plăcii video, iar `--no-gpu` sare peste detectare. Niciuna nu alege resurse la distanță. La pornire și repornire, Play verifică din nou dispozitivele și poate recrea containerele fără să pierzi fișierele. Păstrează opțiunile explicite salvate începând cu 3.3.2. Pentru notebookuri mai vechi, alegerea este automată.

**SELinux:** Dacă Play confirmă că permisiunile blochează accesul la GPU și că dezactivarea etichetării rezolvă problema, poate dezactiva etichetarea doar pentru acel notebook cu GPU. Izolarea lui scade. Politica sistemului, notebookurile pe procesor și serviciile proxy nu se schimbă. Pentru a impune etichetarea, rulează într-un terminal POSIX și apoi repornește notebookurile:

```bash
NAIJ_GPU_ALLOW_UNLABELED=0 naij play manager update --yes
```

Setează din nou `0` dacă treci de la o versiune care nu memora alegerea. Folosește `1` pentru a reveni la selecția automată.

## Istoricul operațiilor

Dacă descărcarea durează, pune lansarea în coadă cu `--detach` în loc de `--open`. Play afișează identificatorul operației. Copiază-l exact în locul lui `ID` de mai jos.

```bash
naij play ORG/COMP --detach
naij play operations --competition ORG/COMP
naij play operation ID
naij play operation ID --wait
```

Nu ai nevoie de un concurs selectat pentru a vedea istoricul. De exemplu, `naij play operations --status failed --action pull --limit 20 --offset 0 --json` arată descărcările eșuate recent, durata, rezumatul erorilor cu informațiile sensibile mascate și `next_offset`. Limita este 1–200. Descărcările nu au un termen fix. La lansare sau recreare, `--wait-timeout` limitează doar timpul de pornire a serviciilor **după** descărcare.

- Vezi ultimele mesaje ale serviciilor cu `naij play logs ORG/COMP --tail 50`. Adaugă `--follow` pentru a vedea mesajele noi pe măsură ce apar. Verifică jurnalul înainte de a-l distribui, chiar dacă datele sensibile sunt mascate.
- Pentru a cere anularea unei anumite operații, folosește `naij play operation ID --cancel`. `naij play cancel ORG/COMP` vizează cea mai recentă operație în așteptare sau în curs pentru acel concurs.
- Cererile identice simultane folosesc aceeași operație. Dacă vezi `competition_busy`, așteaptă să se termine operația incompatibilă sau anuleaz-o. După repornirea managerului, operațiile neterminate apar ca `interrupted`. Verifică `naij play status ORG/COMP` și repetă doar acțiunea încă necesară. Un spațiu oprit intenționat rămâne oprit.

## Actualizarea și recuperarea managerului

Verifică mai întâi `naij play manager status`. Pentru manager folosește `naij play manager stop`, `naij play manager start` sau `naij play manager restart`. Pentru un singur notebook, folosește comenzile de concurs de mai sus. `naij play manager sync-credentials` retrimite managerului datele de autentificare Nitro salvate.

Rulează `naij play manager update --yes` ca să aprobi actualizarea. Versiunile oficiale mai vechi cu etichetă de versiune exactă se actualizează automat și înainte de folosirea Play, lansarea interfeței TUI, instalare, pornire sau repornire. Adresa, setările TLS, starea și proiectele rămân intacte. Actualizarea automată nu schimbă imaginile actuale, mai noi, locale, personalizate sau fixate prin digest. Dacă noul manager nu trece verificarea de funcționare, CLI-ul restabilește imaginea și configurația anterioare și repornește managerul. Verifică starea și rulează [diagnosticul](/nitro-ai-judge-cli/ro/troubleshooting/) înainte să încerci din nou.

**Treci de la 2.x?** La instalare, Play doar inspectează datele generate pe care le recunoaște și etichetele Compose corespunzătoare. Prima acțiune asupra unui spațiu vechi verificat oprește containerul vechi. Play refolosește volumul existent sau copiază fișierele din container într-un volum nou. Verifică ambele adrese noi înainte de a elimina containerul și rețeaua veche. Dacă migrarea eșuează, elimină obiectele nou create și repornește containerul vechi. Păstrează intacte fișierele și volumele vechi în timpul recuperării.

## Șterge doar ce nu mai folosești

Fă mai întâi o copie de siguranță. Comenzile au efecte diferite:

- `naij play delete-container ORG/COMP` elimină containerele și rețeaua privată, dar păstrează `/home/jovyan`. Le poți recrea cu `naij play ORG/COMP`.
- După eliminarea containerelor, `naij play delete-image ORG/COMP` șterge etichetele imaginilor concursului și uită alegerea imaginii de rezervă. Imaginile de rezervă comune și fișierele proiectului rămân.
- **`naij play delete-workspace ORG/COMP` șterge definitiv datele spațiului de lucru.** Tastează identificatorul complet la confirmare. În automatizări este obligatoriu `--force`, care sare peste confirmare. Comanda nu șterge [datele de autentificare Google comune](/nitro-ai-judge-cli/ro/safety/).
- `naij play manager uninstall` elimină containerul și rețeaua managerului, dar păstrează configurația, starea privată, informațiile despre concursuri, imaginile și spațiile de lucru. **`naij play manager purge --force` șterge doar starea privată SQLite a managerului**, inclusiv datele de autentificare salvate de el și istoricul operațiilor. Nu șterge proiectele.

## Acces prin rețeaua locală și TLS

Pentru antrenament individual, păstrează adresa locală implicită. Pe o rețea de încredere, înlocuiește exemplele de mai jos cu fișierele certificatului TLS și cheii private și cu adresa publică HTTPS corespunzătoare. `0.0.0.0` expune managerul pe toate interfețele. Pentru o adresă accesibilă din afara calculatorului sunt obligatorii toate cele trei opțiuni TLS.

```bash
naij play manager install --bind 0.0.0.0 --port 51123 \
  --tls-cert /absolute/path/cert.pem \
  --tls-key /absolute/path/key.pem \
  --public-url https://play.example.test:51123
```

Folosește tokenul separat al panoului din `~/.naij/play-manager/dashboard-login-token`, niciodată tokenul CLI. Managerul în modul LAN nu oferă integrarea Colab. La clasă, dă fiecărui elev identificatorul concursului, nu datele de acces la un manager comun. Vezi [siguranța conturilor](/nitro-ai-judge-cli/ro/safety/) și [detaliile despre arhitectură și recuperare](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/docs/play-manager.md).
