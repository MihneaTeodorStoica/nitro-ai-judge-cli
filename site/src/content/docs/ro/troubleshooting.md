---
title: Rezolvarea problemelor
description: Verifică setările fără să le modifici, recuperează accesul, consultă date offline și repornește un spațiu de lucru Play blocat.
head:
  - tag: meta
    attrs: {property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png'}
  - tag: meta
    attrs: {name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png'}
---

## Începe cu o verificare care nu schimbă nimic

```bash
naij doctor
```

Caută prima verificare eșuată. Raportul arată versiunile, sursele setărilor, permisiunile, expirarea datelor de autentificare, accesibilitatea API-ului fără autentificare, configurația Compose și a containerelor, precum și identitatea, starea și compatibilitatea managerului instalat. Dacă o verificare eșuează, comanda întoarce un cod diferit de zero, chiar dacă `naij doctor --json` produce un raport complet.

Comanda nu te autentifică, nu reînnoiește tokenuri, nu migrează fișiere, nu schimbă permisiuni, nu repară nimic și nu pornește containere. Dacă doar verificările Play eșuează, poți în continuare [consulta concursuri și probleme](/nitro-ai-judge-cli/ro/contest/) fără un motor de containere.

## Sesiune expirată sau acces refuzat?

- **Sesiune expirată:** CLI-ul încearcă să reînnoiască tokenul de acces. Dacă nu reușește, rulează `naij login`, apoi încearcă din nou `naij contests --all`. [Interfața TUI](/nitro-ai-judge-cli/ro/terminal/) mai încearcă o dată și, dacă este nevoie, deschide formularul de autentificare.
- **Primești în continuare `403` după reînnoire:** Judge a refuzat accesul. Verifică dacă ai ales contul și concursul potrivite și dacă ai dreptul de a folosi fișierele respective. Întreabă organizatorul dacă ai nelămuriri. Autentificările repetate și imaginile de rezervă nu schimbă drepturile de acces.
- **CLI-ul funcționează, dar Play este deconectat:** Verifică `naij play manager status`, apoi folosește `naij play manager sync-credentials` ca să retrimiți datele de autentificare Nitro salvate. Este normal ca **Nitro Contestant Cloud** să ceară o autentificare separată în browser. Vezi [cum se deosebesc sesiunile](/nitro-ai-judge-cli/ro/safety/).
- **Date de autentificare ilizibile sau selecție greșită:** Urmează [pașii de recuperare a datelor locale](/nitro-ai-judge-cli/ro/safety/). Verifică selecția curentă cu `naij use` înainte să o schimbi.

## Nu ai internet sau lista pare veche

```bash
naij cache status
naij ls --offline
naij show --offline
```

`ls` listează înregistrările din selecția salvată, iar `show` afișează elementul selectat. Modul offline folosește doar datele din cache, fără autentificare. Datele pot fi incomplete și nu poți verifica dacă mai sunt actuale. Interfața TUI păstrează la vedere concursurile, problemele și soluțiile trimise din cache dacă actualizarea eșuează.

Nu șterge singura copie disponibilă offline. Când ai din nou conexiune, rulează comanda online obișnuită. Dacă o categorie a rămas neactualizată, folosește `naij cache clear tasks`, înlocuind `tasks` cu `contests` sau `submissions` după caz, apoi încarcă datele din nou. Ștergerea datelor din cache păstrează datele de autentificare și selecția.

## Play nu găsește motorul sau Compose

1. Pornește motorul folosit la instalare. Verifică dacă acceptă containere Linux și Compose și dacă utilizatorul tău are acces la socketul API local. Conexiunile la distanță prin SSH și TCP nu sunt acceptate. Un alt motor s-ar putea să nu vadă volumele existente.
2. Rulează din nou `naij doctor`. Dacă lipsește managerul, urmează [pașii de instalare](/nitro-ai-judge-cli/ro/play/). Dacă este instalat, dar oprit, rulează `naij play manager start`, apoi `naij play manager status`.
3. Dacă alt program folosește portul implicit, lasă-l să ruleze. Pentru o instalare nouă, alege un port local liber, de exemplu `naij play manager install --bind 127.0.0.1 --port 51124`. Deschide adresa configurată cu `naij play manager open`.

Dacă managerul actualizat nu trece verificarea de funcționare, CLI-ul încearcă să restabilească configurația anterioară. Verifică starea înainte să încerci din nou. Nu șterge starea managerului sau un proiect pentru a rezolva o problemă de conectare. Vezi [recuperarea managerului și migrarea de la 2.x](/nitro-ai-judge-cli/ro/play/).

## Descărcarea imaginii a eșuat sau nu se deschide notebookul

Înlocuiește `ORG/COMP` cu identificatorul concursului. Verifică unde s-a oprit pornirea:

```bash
naij play status ORG/COMP
naij play operations --competition ORG/COMP --limit 5
naij play logs ORG/COMP --tail 50
```

- **Descărcare în curs:** Imaginile mari pot necesita timp. Descărcările nu au un termen fix. `--wait-timeout` limitează doar timpul de pornire a serviciilor după descărcare. Verifică spațiul pe disc și conexiunea la registrul de imagini.
- **Eroare de registru:** Dacă imaginile concursului lipsesc sau registrul refuză descărcarea, Play încearcă alte nume, apoi o imagine de rezervă pentru acel serviciu. Erorile explicite de autentificare, depășirea limitei de cereri și erorile de conectare opresc descărcarea. Rezolvă problema de acces la registru sau așteaptă resetarea limitei, apoi încearcă din nou `naij play pull ORG/COMP`. `--pull never` nu poate descărca o imagine lipsă.
- **Placă video obligatorie, dar indisponibilă:** Dacă poți lucra pe procesor, salvează proiectul și folosește `naij play recreate ORG/COMP --no-gpu`. Citește [cum afectează SELinux izolarea notebookurilor cu GPU](/nitro-ai-judge-cli/ro/play/) înainte să schimbi setările.
- **Manager funcțional, notebook indisponibil:** Starea managerului nu indică starea notebookului. Pornește un spațiu oprit cu `naij play start ORG/COMP`. Dacă lipsesc containerele, folosește `naij play ORG/COMP`. Când spațiul e pornit și serviciile funcționează, folosește `naij play open ORG/COMP` în locul unei adrese vechi salvate în browser.

## Lipsește Python (Google Colab)

Verifică imaginea **notebookului** în rezultatul comenzii `naij play status ORG/COMP --json`, la `data.images.notebook.name`. Marcajul `image_fallback` poate apărea și când doar proxy-ul folosește o imagine de rezervă. Un notebook specific concursului sau un manager în modul LAN nu oferă această integrare. Folosește local **Python 3**. Opțiunea `--no-gpu` nu activează Colab.

Dacă aveai deja un notebook local de rezervă înainte de actualizarea CLI-ului, rulează `naij play manager update --yes`. Salvează fișierele și eliberează eventualele resurse de calcul la distanță. Folosește `naij play restart ORG/COMP` dacă spațiul este pornit sau `naij play start ORG/COMP` dacă este oprit, apoi reîncarcă JupyterLab. Pentru o imagine locală mai veche, vezi [cum actualizezi imaginile](/nitro-ai-judge-cli/ro/play/) și [cum verifici disponibilitatea Colab](/nitro-ai-judge-cli/ro/colab/).

## S-a închis terminalul sau s-a întrerupt o operație

Închiderea terminalului nu îți spune dacă managerul a terminat operația. Găsește operația exactă cu `naij play operations --competition ORG/COMP`. Înlocuiește `ID` cu identificatorul ei:

- `queued` sau `running`: folosește `naij play operation ID --wait`. Dacă vrei să oprești acea operație, cere anularea cu `naij play operation ID --cancel` și verifică din nou starea. O cerere incompatibilă poate primi `competition_busy`.
- `interrupted`, `failed` sau `cancelled`: consultă `naij play operation ID` și `naij play status ORG/COMP`. Managerul verifică starea reală a containerelor după repornire. Rezolvă problema semnalată și repetă doar acțiunea neterminată.
- `complete`: verifică starea spațiului de lucru înainte de o nouă lansare. Dacă funcționează, redeschide-l cu `naij play open ORG/COMP`.

Încă ai probleme? [Trimite o sesizare cu pași de reproducere](/nitro-ai-judge-cli/ro/contribute/), versiunea, sistemul de operare, motorul folosit și pasul care a eșuat. Elimină mai întâi datele personale și secretele. [Raportează vulnerabilitățile în privat](/nitro-ai-judge-cli/ro/safety/).
