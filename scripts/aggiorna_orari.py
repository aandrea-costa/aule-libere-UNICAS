#!/usr/bin/env python3
"""
Aggiorna gli orari delle aule di Ingegneria UNICAS.

Cosa fa, ogni volta che viene eseguito:
  1. capisce l'anno accademico e il semestre in corso dalla data di oggi;
  2. apre la pagina "Orario delle lezioni" di Ingegneria e trova la pagina di quell'anno;
  3. scarica i PDF degli orari di quel semestre;
  4. legge la griglia di ogni PDF (giorni, ore, aule) e scrive data/orari.json;
  5. aggiorna l'elenco delle aule da data/aule.json, se la pagina delle aule e' leggibile;
  6. scrive sempre data/stato.json con l'esito, che il sito mostra in fondo alla pagina.

Lo script non cancella mai i dati vecchi se non riesce a leggerne di nuovi.
Uso:  python scripts/aggiorna_orari.py            (normale)
      python scripts/aggiorna_orari.py file.pdf   (prova la lettura di un PDF locale)
"""
from __future__ import annotations

import datetime as dt
import io
import json
import re
import statistics
import sys
import unicodedata
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import pdfplumber
import requests
from bs4 import BeautifulSoup

BASE = "https://www.unicas.it/didattica/segreterie-didattiche/ufficio-per-la-didattica-area-di-ingegneria/"
ORARI_URL = BASE + "orario-delle-lezioni/"
AULE_URL = BASE + "aule-didattiche-e-informatiche/"
ROMA = ZoneInfo("Europe/Rome")

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/pdf,*/*;q=0.8",
    "Accept-Language": "it-IT,it;q=0.9,en;q=0.8",
    "Referer": "https://www.unicas.it/",
}
HTTP = requests.Session()
HTTP.headers.update(BROWSER)
try:  # imita anche l'impronta di rete di Chrome: serve se il sito blocca i programmi automatici
    from curl_cffi import requests as CHROME
except ImportError:
    CHROME = None

GIORNI = {
    "lunedi": 0, "monday": 0, "martedi": 1, "tuesday": 1, "mercoledi": 2, "wednesday": 2,
    "giovedi": 3, "thursday": 3, "venerdi": 4, "friday": 4, "sabato": 5, "saturday": 5,
}
MESI = {m: i + 1 for i, m in enumerate(
    "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split())}
ORDINALI = {"primo": 1, "secondo": 2, "terzo": 3, "first": 1, "second": 2, "third": 3}

# Codici aula: 1N.1, 2S.4, 1.2, 1S.1/A ... (non preceduti da altre lettere/punti: esclude FR.1.1 di Frosinone)
RE_AULA = re.compile(r"(?<![\w.])([12][NS]?\.\d)(?:\s*/\s*([AB]))?(?![\w]|\.\d)", re.I)
RE_ORA = re.compile(r"^(\d{1,2})[:.](\d{2})(?:\s*-\s*(\d{1,2})[:.](\d{2}))?")


# --------------------------------------------------------------------------- utilità
def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", s.lower())


def scarica(url: str) -> bytes:
    """Scarica una pagina o un PDF. Se il sito risponde 'vietato', riprova presentandosi come Chrome."""
    tentativi = []
    r = HTTP.get(url, timeout=60)
    if r.ok:
        return r.content
    tentativi.append(f"requests {r.status_code} (server: {r.headers.get('server', '?')})")
    if CHROME is not None:
        for profilo in ("chrome", "safari", "firefox"):
            try:
                r2 = CHROME.get(url, impersonate=profilo, headers={"Accept-Language": BROWSER["Accept-Language"]},
                                timeout=60)
            except Exception as e:
                tentativi.append(f"{profilo}: {e}")
                continue
            if r2.status_code == 200:
                return r2.content
            tentativi.append(f"{profilo} {r2.status_code}")
    raise RuntimeError(f"il sito UNICAS ha rifiutato la richiesta per {url} [{'; '.join(tentativi)}]")


def pagina(url: str) -> BeautifulSoup:
    return BeautifulSoup(scarica(url), "html.parser")


def periodo(oggi: dt.date) -> tuple[int, int]:
    """(anno di inizio dell'a.a., semestre). Ago-gen = I semestre, feb-lug = II semestre."""
    anno = oggi.year if oggi.month >= 8 else oggi.year - 1
    sem = 1 if (oggi.month >= 8 or oggi.month == 1) else 2
    return anno, sem


def scrivi(nome: str, dati) -> None:
    DATA.mkdir(exist_ok=True)
    (DATA / nome).write_text(json.dumps(dati, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- aule
def aggiorna_aule() -> list[dict]:
    """Legge la tabella delle aule dal sito; se non ci riesce tiene data/aule.json."""
    vecchie = json.loads((DATA / "aule.json").read_text(encoding="utf-8"))
    try:
        soup = pagina(AULE_URL)
        nuove, tipo = [], "Didattica"
        for el in soup.find_all(["h1", "h2", "h3", "h4", "h5", "strong", "p", "tr"]):
            if el.name != "tr":
                t = el.get_text(" ").lower()
                if el.name != "h1" and len(t) < 80:  # h1 = titolo "Aule didattiche e informatiche"
                    if "informatic" in t and "didattic" not in t:
                        tipo = "Informatica"
                    elif "didattic" in t and "informatic" not in t:
                        tipo = "Didattica"
                continue
            celle = [c.get_text(" ", strip=True) for c in el.find_all(["td", "th"])]
            if len(celle) < 2:
                continue
            m = RE_AULA.match(celle[0].strip())
            posti = re.search(r"\d+", celle[1] or "")
            if not m or not posti:
                continue
            codice = m.group(1).upper() + (f"/{m.group(2).upper()}" if m.group(2) else "")
            nuove.append({"codice": codice, "nome": celle[0].strip(), "posti": int(posti.group()),
                          "posizione": celle[2].strip() if len(celle) > 2 else "", "tipo": tipo})
        # accettiamo la lista nuova solo se sembra completa
        if len(nuove) >= max(10, len(vecchie) * 0.7) and len({a["codice"] for a in nuove}) == len(nuove):
            scrivi("aule.json", nuove)
            return nuove
    except Exception as e:  # la lista delle aule cambia di rado: va bene tenere quella salvata
        print(f"[aule] uso l'elenco salvato ({e})")
    return vecchie


def codici_in(testo: str, noti: set[str]) -> list[str]:
    out = []
    for m in RE_AULA.finditer(testo):
        base = m.group(1).upper()
        if m.group(2):
            cand = [f"{base}/{m.group(2).upper()}"]
        elif base in noti:
            cand = [base]
        else:  # es. "1S.1" senza A/B: vale per entrambe le metà
            cand = [c for c in noti if c.startswith(base + "/")]
        out += [c for c in cand if c in noti and c not in out]
    return out


# --------------------------------------------------------------------------- ricerca PDF
def trova_pagina_anno(anno: int) -> tuple[str, str]:
    soup = pagina(ORARI_URL)
    anni = []
    for a in soup.find_all("a", href=True):
        testo = a.get_text(" ", strip=True) + " " + a["href"]
        m = re.search(r"(20\d\d)\s*[/-]\s*(20\d\d)", testo)
        if m and int(m.group(2)) == int(m.group(1)) + 1 and "orario-delle-lezioni" in a["href"]:
            anni.append((int(m.group(1)), urljoin(ORARI_URL, a["href"])))
    if not anni:
        raise RuntimeError("Nella pagina 'Orario delle lezioni' non trovo i link agli anni accademici.")
    esatti = [u for y, u in anni if y == anno]
    if esatti:
        return esatti[0], f"{anno}/{anno + 1}"
    y, u = max(anni)  # anno non ancora pubblicato: usiamo il più recente
    return u, f"{y}/{y + 1}"


def trova_pdf(url_anno: str, anno: int, sem: int) -> tuple[list[dict], BeautifulSoup]:
    soup = pagina(url_anno)
    trovati = []
    for a in soup.find_all("a", href=True):
        href = urljoin(url_anno, a["href"])
        if ".pdf" not in href.lower():
            continue
        testo = a.get_text(" ", strip=True)
        nome = href.rsplit("/", 1)[-1].lower()
        m_sem = re.search(r"\b(I{1,2})\s*semestre", testo, re.I)
        s = (len(m_sem.group(1)) if m_sem else
             int(m.group(1)) if (m := re.search(r"(\d)\s*sem", nome)) else None)
        m_anni = re.search(r"(20\d\d)-(20\d\d)", nome)
        if s != sem or (m_anni and int(m_anni.group(1)) != anno):
            continue
        livello = "Magistrale" if re.search(r"(^|[^a-z])lm", nome) else "Triennale"
        ord_ = next((v for k, v in ORDINALI.items() if k in testo.lower()), None)
        if ord_ is None and (m := re.search(r"(\d)[-_ ]?anno", nome)):
            ord_ = int(m.group(1))
        trovati.append({"url": href, "testo": testo, "livello": livello, "anno": ord_,
                        "titolo": f"Laurea {livello.lower()} – {ord_ or '?'}° anno – {sem}° semestre"})
    # i link con un testo visibile sono quelli "ufficiali"; quelli senza testo sono spesso vecchie versioni
    visibili = [p for p in trovati if p["testo"]]
    scelti = visibili or trovati
    unici, visti = [], set()
    for p in scelti:
        chiave = (p["livello"], p["anno"]) if visibili else p["url"]
        if chiave not in visti:
            visti.add(chiave)
            unici.append(p)
    return unici, soup


def date_lezioni(soup: BeautifulSoup, anno: int, sem: int) -> dict | None:
    """Prima e ultima data di lezione citate nella pagina dell'anno, dentro la finestra del semestre."""
    testo = soup.get_text(" ").lower()
    date = []
    for g, mese, a in re.findall(r"(\d{1,2})\s+(" + "|".join(MESI) + r")\s+(20\d\d)", testo):
        try:
            date.append(dt.date(int(a), MESI[mese], int(g)))
        except ValueError:
            pass
    for g, mm, a in re.findall(r"\b(\d{1,2})/(\d{1,2})/(20\d\d)\b", testo):
        try:
            date.append(dt.date(int(a), int(mm), int(g)))
        except ValueError:
            pass
    da, a_ = ((dt.date(anno, 9, 1), dt.date(anno + 1, 1, 31)) if sem == 1
              else (dt.date(anno + 1, 2, 1), dt.date(anno + 1, 7, 31)))
    dentro = sorted(d for d in date if da <= d <= a_)
    if len(dentro) < 2:
        return None
    return {"inizio": dentro[0].isoformat(), "fine": dentro[-1].isoformat()}


# --------------------------------------------------------------------------- lettura della griglia
# Formato dei PDF (dal 2026/27): una pagina per corso di laurea, le ore in colonna in alto
# ("ora 09:00 10:00 ..." oppure "time 9:00 AM ..."), i giorni in riga a sinistra. Sotto ogni giorno
# ci sono le righe con il nome dei corsi e poi una riga "aula"/"room" con le aule, ora per ora.
ETICHETTE_ORA = {"ora", "orario", "time", "hour", "hours"}
ETICHETTE_AULA = {"aula", "aule", "room", "rooms"}


def centro(o) -> tuple[float, float]:
    return (o["x0"] + o["x1"]) / 2, (o["top"] + o["bottom"]) / 2


def stessa_riga(a, b, tol=3.5) -> bool:
    return abs(centro(a)[1] - centro(b)[1]) < tol


def colonne_ore(words, page) -> tuple[list[dict], float] | None:
    """Trova la riga d'intestazione con le ore e restituisce le colonne (x0, x1, da, a)."""
    ore = []
    for w in words:
        m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", w["text"])
        if not m:
            continue
        h, mi = int(m.group(1)), int(m.group(2))
        pm = any(v["text"].upper() == "PM" and stessa_riga(v, w) and 0 <= v["x0"] - w["x1"] < 20 for v in words)
        if pm and h < 12:
            h += 12
        if 7 <= h <= 22 and mi < 60:
            ore.append((w, h * 60 + mi))
    righe: list[list] = []
    for w, t in sorted(ore, key=lambda o: centro(o[0])[1]):
        if righe and stessa_riga(righe[-1][0][0], w):
            righe[-1].append((w, t))
        else:
            righe.append([(w, t)])
    righe = [r for r in righe if len(r) >= 5]
    if not righe:
        return None
    riga = sorted(righe[0], key=lambda o: o[0]["x0"])
    passo = statistics.median([b[0]["x0"] - a[0]["x0"] for a, b in zip(riga, riga[1:])])
    durata = statistics.median([b[1] - a[1] for a, b in zip(riga, riga[1:])]) or 60
    # bordo sinistro di ogni colonna: la linea verticale della tabella subito a sinistra dell'ora
    # (l'ora può essere allineata a sinistra o centrata nella cella); senza linee, l'inizio dell'ora
    y_ora = centro(riga[0][0])[1]
    linee = sorted(e["x0"] for e in page.edges
                   if e["orientation"] == "v" and e["top"] - 2 <= y_ora <= e["bottom"] + 2)
    bordi = []
    for w, _ in riga:
        cand = [x for x in linee if w["x0"] - passo * 0.6 < x <= w["x0"] + 1]
        bordi.append(max(cand) if cand else w["x0"] - 2)
    bordi.append(bordi[-1] + passo)
    colonne = []
    for j, (w, t) in enumerate(riga):
        fine = riga[j + 1][1] if j + 1 < len(riga) else t + durata
        colonne.append({"x0": bordi[j], "x1": bordi[j + 1], "da": t, "a": fine})
    return colonne, max(w["bottom"] for w, _ in riga)


def leggi_pagina(page, noti: set[str]) -> list[dict]:
    words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
    intestazione = " ".join(w["text"] for w in words if w["top"] < page.height * 0.25).lower()
    if "frosinone" in intestazione:  # le aule di Frosinone non ci interessano
        return []
    trovato = colonne_ore(words, page)
    if not trovato:
        return []
    colonne, sotto_ore = trovato
    sinistra = colonne[0]["x0"]
    a_sinistra = [w for w in words if w["x1"] <= sinistra + 4 and w["top"] > sotto_ore]
    righe_aula = sorted((w for w in a_sinistra if norm(w["text"]) in ETICHETTE_AULA), key=lambda w: w["top"])
    giorni = [(w, GIORNI[norm(w["text"])]) for w in a_sinistra if norm(w["text"]) in GIORNI]

    def colonna(x):
        return next((c for c in colonne if c["x0"] <= x < c["x1"]), None)

    lezioni = []
    sopra = sotto_ore
    for etichetta in righe_aula:
        y_aula = etichetta["top"]
        # il giorno è l'etichetta a sinistra tra la riga "aula" precedente e questa
        g = [(w, d) for w, d in giorni if sopra - 2 < centro(w)[1] < etichetta["bottom"] + 2]
        if g:
            giorno = g[-1][1]
            celle: dict[int, list] = {}
            for w in words:
                x, y = centro(w)
                c = colonna(x)
                if c is None or x < sinistra:
                    continue
                if stessa_riga(w, etichetta):
                    celle.setdefault(colonne.index(c), [[], []])[1].append(w)
                elif sopra + 1 < y < y_aula:
                    celle.setdefault(colonne.index(c), [[], []])[0].append(w)
            for k, (titolo_w, aule_w) in celle.items():
                aule = codici_in(" ".join(w["text"] for w in sorted(aule_w, key=lambda w: w["x0"])), noti)
                if not aule:
                    continue
                titolo = " ".join(w["text"] for w in sorted((w for w in titolo_w if w["text"] not in "\\+-–/"), key=lambda w: (round(w["top"]), w["x0"])))
                titolo = re.sub(r"\s+", " ", titolo).strip(" -–:\\")[:90]
                for aula in aule:
                    lezioni.append({"aula": aula, "giorno": giorno, "da": colonne[k]["da"],
                                    "a": colonne[k]["a"], "corso": titolo})
        sopra = etichetta["bottom"]
    # ore consecutive della stessa lezione nella stessa aula -> un'unica lezione
    lezioni.sort(key=lambda l: (l["aula"], l["giorno"], l["da"]))
    unite: list[dict] = []
    for l in lezioni:
        p = unite[-1] if unite else None
        if p and (p["aula"], p["giorno"], p["corso"]) == (l["aula"], l["giorno"], l["corso"]) and p["a"] == l["da"]:
            p["a"] = l["a"]
        else:
            unite.append(dict(l))
    return unite


def leggi_pdf(contenuto: bytes, noti: set[str]) -> list[dict]:
    lezioni = []
    with pdfplumber.open(io.BytesIO(contenuto)) as pdf:
        for page in pdf.pages:
            lezioni += leggi_pagina(page, noti)
    return lezioni


def unisci(lezioni: list[dict]) -> dict:
    """aula -> lista ordinata di lezioni, senza doppioni (corsi in comune tra più lauree)."""
    per_aula: dict[str, list[dict]] = {}
    for l in lezioni:
        lst = per_aula.setdefault(l["aula"], [])
        uguale = next((x for x in lst if x["g"] == l["giorno"] and x["da"] == l["da"] and x["a"] == l["a"]), None)
        if uguale:
            # stesso corso scritto diversamente (es. "C O R S O" con lettere spaziate): tieni la versione più pulita
            if l["corso"] and norm(l["corso"]) in norm(uguale["corso"]):
                if norm(l["corso"]) == norm(uguale["corso"]) and l["corso"].count(" ") < uguale["corso"].count(" "):
                    uguale["corso"] = l["corso"]
                continue
            if l["corso"] and norm(uguale["corso"]) in norm(l["corso"]):
                uguale["corso"] = l["corso"][:160]
            elif l["corso"]:
                uguale["corso"] = (uguale["corso"] + " · " + l["corso"]).strip(" ·")[:160]
            continue
        lst.append({"g": l["giorno"], "da": l["da"], "a": l["a"], "corso": l["corso"], "fonte": l["fonte"]})
    for lst in per_aula.values():
        lst.sort(key=lambda x: (x["g"], x["da"]))
    return dict(sorted(per_aula.items()))


# --------------------------------------------------------------------------- main
def main() -> None:
    adesso = dt.datetime.now(ROMA)
    anno, sem = periodo(adesso.date())
    stato = {"ultimo_controllo": adesso.isoformat(timespec="minutes"), "esito": "ok", "messaggio": "", "avvisi": []}
    try:
        aule = aggiorna_aule()
        noti = {a["codice"] for a in aule}
        url_anno, aa = trova_pagina_anno(anno)
        pdfs, soup_anno = trova_pdf(url_anno, int(aa[:4]), sem)
        if not pdfs:
            stato["esito"] = "attesa"
            stato["messaggio"] = (f"Gli orari del {sem}° semestre {aa} non sono ancora pubblicati: "
                                  "il sito mostra gli ultimi orari disponibili.")
        else:
            tutte, fonti = [], []
            for i, p in enumerate(pdfs):
                try:
                    lez = leggi_pdf(scarica(p["url"]), noti)
                except Exception as e:
                    lez = []
                    stato["avvisi"].append(f"Non riesco a leggere {p['titolo']}: {e}")
                if not lez:
                    stato["avvisi"].append(f"Nessuna lezione a Cassino trovata in: {p['titolo']}")
                for l in lez:
                    l["fonte"] = i
                tutte += lez
                fonti.append({"titolo": p["titolo"], "url": p["url"], "lezioni": len(lez)})
                print(f"{p['titolo']}: {len(lez)} lezioni")
            if not tutte:
                raise RuntimeError("Ho trovato i PDF ma non sono riuscito a leggere nessuna lezione: "
                                   "probabilmente il formato degli orari è cambiato.")
            scrivi("orari.json", {
                "anno_accademico": aa, "semestre": sem, "aggiornato": adesso.isoformat(timespec="minutes"),
                "periodo": date_lezioni(soup_anno, int(aa[:4]), sem), "pagina": url_anno,
                "fonti": fonti, "occupazione": unisci(tutte),
            })
            stato["messaggio"] = f"Orari del {sem}° semestre {aa} letti da {len(fonti)} PDF."
    except Exception as e:
        stato["esito"] = "errore"
        stato["messaggio"] = f"Aggiornamento non riuscito: {e}. Il sito mostra gli ultimi dati salvati."
    print(stato["messaggio"], *stato["avvisi"], sep="\n")
    scrivi("stato.json", stato)


def prova(percorso: str) -> None:
    noti = {a["codice"] for a in json.loads((DATA / "aule.json").read_text(encoding="utf-8"))}
    lez = leggi_pdf(Path(percorso).read_bytes(), noti)
    nomi = "Lun Mar Mer Gio Ven Sab".split()
    for l in sorted(lez, key=lambda l: (l["aula"], l["giorno"], l["da"])):
        print(f"{l['aula']:7} {nomi[l['giorno']]} {l['da']//60:02}:{l['da']%60:02}-{l['a']//60:02}:{l['a']%60:02}  {l['corso']}")
    print(f"\n{len(lez)} lezioni trovate")


if __name__ == "__main__":
    prova(sys.argv[1]) if len(sys.argv) > 1 else main()
