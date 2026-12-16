---
title: "Alege Python 3 sau Google Colab"
description: "Află când poți conecta un notebook Play local la Google Colab și ce date trimiți."
head:
  - tag: meta
    attrs: { property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png' }
  - tag: meta
    attrs: { name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png' }
---

[Deschide un spațiu de lucru](/nitro-ai-judge-cli/ro/replay/) și caută secțiunea **Notebook**. **Python 3** rulează local. Alege-l dacă ai imaginea specifică unui concurs sau un manager în rețeaua locală (LAN). Niciunul nu include integrarea Play cu Colab. Numai versiunea actuală a imaginii de rezervă, pe un manager local, oferă **Python (Google Colab)**.

![Opțiunile din secțiunea Notebook în JupyterLab: Python 3 (ipykernel) și Python (Google Colab)](/nitro-ai-judge-cli/media/colab-launcher.png)

## Înainte de conectare

- Verifică regulamentul concursului și licența datelor. Dacă nu ai voie să trimiți fișierele la Google, lucrează local.
- **Orice notebook Play al acestui manager poate citi, înlocui sau șterge datele comune de autentificare Google.** Rulează numai cod de încredere în toate notebookurile. Ștergerea unui spațiu de lucru nu șterge aceste date. Vezi [cum se păstrează datele contului](/nitro-ai-judge-cli/ro/safety/).
- Fișierele selectate pot ajunge la Google. Modificările de la distanță pot suprascrie fișiere locale. Fă o copie de siguranță și pregătește un subdosar al proiectului doar cu fișierele pe care ai voie să le trimiți.
- Imaginea de rezervă permite accesul la serviciile Google necesare pentru autentificare și Colab, nu la orice site. Și codul din notebook poate folosi aceste servicii.
- [Limitele de utilizare și resursele disponibile la Google variază](https://research.google.com/colaboratory/faq.html). Nu ai garanția că primești o placă video sau că o poți folosi gratuit. Verifică tarifele. **Eliberează resursele de la distanță înainte să oprești Play**: oprirea containerului local nu garantează oprirea facturării.

## Folosește un nucleu la distanță

1. Dacă sunt îndeplinite condițiile de mai sus, alege **Python (Google Colab)**. Autentifică-te la Google în browser.
2. Verifică permisiunile cerute. Aprobă doar subdosarul proiectului și resursele disponibile care se încadrează în buget. Anulează dacă nu îți sunt clare permisiunile sau costurile.
3. Rulează o celulă simplă. Verifică întâi conexiunea și rezultatul. La final, salvează, verifică fișierele sincronizate și eliberează resursele.

Nu există comanda `naij play colab`. Nu ai nevoie de încă un container sau de o instalare Jupyter pe calculator.

## Dacă opțiunea lipsește

Rulează `naij play status ORG/COMP --json` cu identificatorul tău. Verifică `data.images.notebook.name`: `image_fallback` poate indica doar folosirea unui proxy de rezervă. Play încearcă două nume de imagini **pentru fiecare serviciu** și trece automat la imaginea de rezervă numai dacă ambele lipsesc sau accesul la ambele este refuzat. Nu poți forța alegerea. `--no-gpu` dezactivează doar accesul la placa video locală.

După actualizarea clientului, salvează și rulează `naij play manager update --yes`. Dacă mediul cu imaginea de rezervă rulează, folosește `naij play restart ORG/COMP`. Dacă este oprit, folosește `naij play start ORG/COMP`. Reîncarcă JupyterLab. O imagine veche din cache poate să nu includă extensia. Vezi [actualizarea imaginilor](/nitro-ai-judge-cli/ro/play/). Dacă Play alege imaginea concursului, continuă cu **Python 3**.
