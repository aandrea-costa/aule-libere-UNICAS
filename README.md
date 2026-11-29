# Aule libere · Ingegneria Cassino (UNICAS)

Un sito che mostra, all'ora in cui lo apri, quali aule di Ingegneria a Cassino sono libere e fino a che ora.

- **Si aggiorna da solo.** Ogni notte GitHub esegue `scripts/aggiorna_orari.py`. Lo script capisce l'anno accademico e il semestre in corso, trova i PDF degli orari sul sito di Ingegneria, li legge e salva il risultato in `data/orari.json`.
- **Non perde mai i dati.** Se una notte qualcosa va storto, il sito continua a mostrare gli ultimi orari letti, segnala il problema in fondo alla pagina e GitHub ti manda un'email.
- **Fuori dal periodo delle lezioni** (ad esempio a Natale) tutte le aule risultano libere.

## File

| File | A cosa serve |
|---|---|
| `index.html` | il sito |
| `data/aule.json` | elenco delle 24 aule (aggiornato in automatico dalla pagina delle aule) |
| `data/orari.json` | lezioni per aula, giorno e ora (generato dallo script) |
| `data/stato.json` | esito dell'ultimo aggiornamento |
| `scripts/aggiorna_orari.py` | lo script che legge gli orari |
| `.github/workflows/aggiorna.yml` | l'automazione notturna e la pubblicazione su GitHub Pages |

## Provare a mano la lettura di un PDF

```
pip install -r requirements.txt
python scripts/aggiorna_orari.py percorso/del/file.pdf
```

Stampa tutte le lezioni trovate con aula, giorno e orario.
