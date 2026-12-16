---
title: "Instalează naij"
description: "Instalează Nitro AI Judge CLI cu pipx, verifică versiunea și pregătește laptopul pentru antrenament."
head:
  - tag: meta
    attrs: { property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png' }
  - tag: meta
    attrs: { name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social-ro.png' }
---

Ai nevoie de Python 3.10 sau mai nou și de [pipx](https://pipx.pypa.io/stable/installation/). Începe aici chiar dacă vrei să lucrezi doar din tastatură. **Numai Play are nevoie de containere.**

```sh
pipx install nitro-ai-judge-cli
naij --version
naij tui
```

Apare versiunea, apoi lista de concursuri sau formularul de autentificare. Apasă `q` ca să ieși din listă. Dacă terminalul nu găsește comanda `naij`, rulează `pipx ensurepath` și deschide un terminal nou.

## Actualizare sau instalare din surse

Dacă ai instalat programul cu pipx, rulează `pipx upgrade nitro-ai-judge-cli`. Verifică din nou cu `naij --version`. Pe Arch Linux, compară [pachetul AUR întreținut de comunitate](https://aur.archlinux.org/packages/nitro-ai-judge-cli) cu [ultima versiune publicată](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/releases/latest) înainte să alegi.

Pentru instalarea din surse, activează un mediu virtual Python nou și rulează:

```sh
git clone https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli.git
cd nitro-ai-judge-cli
python -m pip install .
```

## Conectează-te cu propriul cont

Rulează `naij login` și introdu datele când ți se cer. Pentru automatizare, `--username USER --password-stdin` citește o linie printr-un canal de intrare, nu din terminalul interactiv. Nu scrie parola în argumentele comenzii. Programul reînnoiește accesul când este posibil. Dacă a expirat și tokenul de reînnoire, autentifică-te din nou.

`naij logout` șterge doar datele de autentificare ale clientului din terminal. Managerul, memoria cache, selecția, istoricul și spațiile de lucru rămân intacte. Vezi [cum se separă conturile](/nitro-ai-judge-cli/ro/safety/).

## Înainte de antrenament

Pornește local Podman sau Docker cu containere Linux și Compose. Ai nevoie de spațiu pe disc și de timp pentru descărcarea imaginilor. Play folosește socketul motorului de containere, deci alege un calculator pe care îl controlezi. Nu ai nevoie de placă video dedicată și nici de Jupyter instalat pe calculator. Dacă apar probleme, rulează `naij doctor`.

[Reia un concurs](/nitro-ai-judge-cli/ro/replay/) sau [încearcă terminalul fără containere](/nitro-ai-judge-cli/ro/terminal/).
