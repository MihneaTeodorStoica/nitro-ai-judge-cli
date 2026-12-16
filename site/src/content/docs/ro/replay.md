---
title: "Reia un concurs"
description: "Deschide un concurs Nitro AI încheiat, încearcă un notebook local și continuă lucrul mai târziu."
head:
  - tag: meta
    attrs: { property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png' }
  - tag: meta
    attrs: { name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png' }
---

Începe cu o singură problemă și un experiment mic. Ai nevoie de [naij, un motor local și Compose](/nitro-ai-judge-cli/ro/install/), de contul tău și de permisiunea de a folosi problema. Poți deschide notebookul fără placă video dedicată. Durata antrenării și memoria necesară depind de problemă.

## 1. Alege un concurs încheiat

```sh
naij login
naij contests --all
```

`--all` include și concursurile care nu sunt promovate. Adaugă `--all-pages` pentru toate paginile. Verifică perioada și drepturile de acces. Copiază identificatorul `organizație/concurs`. Înlocuiește exemplul de mai jos **în fiecare comandă**.

## 2. Deschide JupyterLab

```sh
naij play algolymp/algolymp-preojia-ix-x --open
```

La prima pornire, citește cererea de instalare a managerului local. Acceptă numai dacă îi poți încredința accesul la motorul de containere. Prima descărcare poate dura câteva minute. Play afișează adresa Jupyter. Dacă browserul nu se deschide, intră la adresa afișată. Este posibil ca Nitro Contestant Cloud să îți ceară o autentificare separată în notebook.

În secțiunea **Notebook**, alege **Python 3** pentru lucru local. Dacă vrei să folosești numai procesorul, adaugă `--no-gpu` la comanda Play. Dacă apare și **Python (Google Colab)**, [verifică întâi regulile, datele partajate și costurile](/nitro-ai-judge-cli/ro/colab/).

Scrie `print(2 + 3)` în prima celulă și apasă Shift+Enter. Dacă apare `5`, poți lucra. Salvează notebookul. Pornirea mediului **nu** descarcă fișierele protejate ale problemei și nu trimite o soluție. [Descarcă separat datele permise](/nitro-ai-judge-cli/ro/contest/).

## 3. Verifică starea, oprește mediul și reia lucrul

```sh
naij play status algolymp/algolymp-preojia-ix-x
```

Caută `running` și `healthy`. Dacă lipsește una dintre stări, [verifică operația și jurnalele](/nitro-ai-judge-cli/ro/troubleshooting/). Salvează ce ai lucrat și eliberează orice resursă la distanță **înainte** să oprești Play.

```sh
naij play stop algolymp/algolymp-preojia-ix-x
```

Data viitoare, repetă comanda `naij play … --open` de mai sus. Deschide fișierul salvat în JupyterLab. Fișierele din `/home/jovyan` se păstrează, dar variabilele din memorie se pierd. În imaginea de rezervă, versiunile bibliotecilor pot fi diferite de cele din concurs.

## Antrenament în echipă

Trimite colegilor doar identificatorul concursului și numărul problemei. Fiecare elev folosește contul și spațiul local propriu. Alegeți un eșantion mic de antrenare, comparați o predicție cu regula de evaluare și discutați ce ați schimba. La final, salvați și opriți mediile. Nu trebuie să trimiteți soluții pe platformă.
