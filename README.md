# Aule libere · Ingegneria Cassino (UNICAS)

Un sito che mostra, all'ora in cui lo apri, quali aule di Ingegneria a Cassino sono libere e fino a che ora.

- **Si aggiorna da solo.** Ogni notte alle 3 il Mac esegue `scripts/aggiorna_da_mac.sh`, che lancia `scripts/aggiorna_orari.py` (il sito UNICAS blocca i server di GitHub, quindi il download non può avvenire su GitHub). Lo script capisce l'anno accademico e il semestre in corso, trova i PDF degli orari sul sito di Ingegneria, li legge e salva il risultato in `data/orari.json`. Se i dati cambiano, il Mac fa il push e GitHub ripubblica il sito.
- **Non perde mai i dati.** Se una notte qualcosa va storto, il sito continua a mostrare gli ultimi orari letti, segnala il problema in fondo alla pagina. Il log è in `~/Library/Logs/aule-libere.log`.
- **Fuori dal periodo delle lezioni** (ad esempio a Natale) tutte le aule risultano libere.

## File

| File | A cosa serve |
|---|---|
| `index.html` | il sito |
| `data/aule.json` | elenco delle 24 aule (aggiornato in automatico dalla pagina delle aule) |
| `data/orari.json` | lezioni per aula, giorno e ora (generato dallo script) |
| `data/stato.json` | esito dell'ultimo aggiornamento |
| `scripts/aggiorna_orari.py` | lo script che legge gli orari |
| `scripts/aggiorna_da_mac.sh` | l'aggiornamento notturno dal Mac (scarica, salva, fa il push) |
| `.github/workflows/aggiorna.yml` | la pubblicazione su GitHub Pages a ogni push |

## Aggiornamento notturno sul Mac

Il Mac lancia lo script ogni notte alle 3 tramite `~/Library/LaunchAgents/it.unicas.aule.plist`. Se a quell'ora il Mac dorme, parte appena si risveglia.

```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # una volta sola
scripts/aggiorna_da_mac.sh                                            # aggiornare subito a mano
launchctl unload ~/Library/LaunchAgents/it.unicas.aule.plist         # disattivare
launchctl load ~/Library/LaunchAgents/it.unicas.aule.plist           # riattivare
```

La cartella del progetto non deve stare in Download, Scrivania o Documenti: macOS impedisce ai processi in background di leggerle.

## Provare a mano la lettura di un PDF

```
pip install -r requirements.txt
python scripts/aggiorna_orari.py percorso/del/file.pdf
```

Stampa tutte le lezioni trovate con aula, giorno e orario.
