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
                if "informatic" in el.get_text(" ").lower() and len(el.get_text()) < 80:
                    tipo = "Informatica"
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
def centro(o) -> tuple[float, float]:
    return (o["x0"] + o["x1"]) / 2, (o["top"] + o["bottom"]) / 2


def riquadri(page) -> list[tuple[float, float, float, float]]:
    """Tutte le celle (anche unite) e i rettangoli disegnati nella pagina."""
    boxes = []
    try:
        for t in page.find_tables():
            boxes += [tuple(c) for c in t.cells]
    except Exception:
        pass
    for r in page.rects:
        if r["width"] > 8 and r["height"] > 6:
            boxes.append((r["x0"], r["top"], r["x1"], r["bottom"]))
    return boxes


def box_minimo(boxes, x, y, max_w, max_h, min_h=0):
    cand = [b for b in boxes
            if b[0] - 0.5 <= x <= b[2] + 0.5 and b[1] - 0.5 <= y <= b[3] + 0.5
            and (b[2] - b[0]) <= max_w and min_h <= (b[3] - b[1]) <= max_h]
    return min(cand, key=lambda b: (b[2] - b[0]) * (b[3] - b[1])) if cand else None


def griglie(words, boxes, page_bottom):
    """Trova le intestazioni dei giorni e le etichette delle ore di ogni griglia della pagina."""
    giorni = [(w, GIORNI[norm(w["text"])]) for w in words if norm(w["text"]) in GIORNI]
    righe = []
    for w, g in sorted(giorni, key=lambda t: t[0]["top"]):
        if righe and abs(righe[-1][0][0]["top"] - w["top"]) < 4:
            righe[-1].append((w, g))
        else:
            righe.append([(w, g)])
    righe = [r for r in righe if len({g for _, g in r}) >= 3]
    out = []
    for i, riga in enumerate(righe):
        riga = sorted({g: w for w, g in riga}.items())  # un'intestazione per giorno
        cx = [centro(w)[0] for _, w in riga]
        passo = statistics.median([b - a for a, b in zip(cx, cx[1:])]) if len(cx) > 1 else 100
        colonne = []
        for j, (g, w) in enumerate(riga):
            b = box_minimo(boxes, *centro(w), max_w=passo * 1.6, max_h=60)
            if b:
                x0, x1 = b[0], b[2]
            else:
                x0 = (cx[j - 1] + cx[j]) / 2 if j else cx[j] - passo / 2
                x1 = (cx[j] + cx[j + 1]) / 2 if j + 1 < len(cx) else cx[j] + passo / 2
            colonne.append({"giorno": g, "x0": x0, "x1": x1})
        top = max(w["bottom"] for _, w in riga)
        bottom = righe[i + 1][0][0]["top"] - 2 if i + 1 < len(righe) else page_bottom
        sinistra = min(c["x0"] for c in colonne)

        # etichette delle ore, a sinistra della prima colonna
        etichette = []
        for w in words:
            m = RE_ORA.match(w["text"])
            if not m or not (top - 2 < w["top"] < bottom) or w["x1"] > sinistra + passo * 0.3:
                continue
            h, mi = int(m.group(1)), int(m.group(2))
            if 7 <= h <= 22 and mi < 60:
                fine = int(m.group(3)) * 60 + int(m.group(4)) if m.group(3) else None
                etichette.append((centro(w)[1], h * 60 + mi, fine, w))
        etichette.sort()
        dedup = []
        for e in etichette:
            if not dedup or abs(dedup[-1][0] - e[0]) > 3:
                dedup.append(e)
        if len(dedup) < 3:
            continue
        cy = [e[0] for e in dedup]
        alt = statistics.median([b - a for a, b in zip(cy, cy[1:])])
        durata = statistics.median([b[1] - a[1] for a, b in zip(dedup, dedup[1:])]) or 60
        slot = []
        for k, (y, ini, fin, w) in enumerate(dedup):
            b = box_minimo(boxes, centro(w)[0], y, max_w=passo * 1.5, max_h=alt * 1.4, min_h=alt * 0.5)
            y0, y1 = (b[1], b[3]) if b else (y - alt / 2, y + alt / 2)
            fine = fin or (dedup[k + 1][1] if k + 1 < len(dedup) else ini + durata)
            slot.append({"y0": y0, "y1": y1, "da": ini, "a": fine})
        out.append({"top": top, "bottom": bottom, "colonne": colonne, "slot": slot,
                    "passo": passo, "alt": alt})
    return out


def leggi_pagina(page, noti: set[str]) -> list[dict]:
    words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
    boxes = riquadri(page)
    lezioni = []
    for gr in griglie(words, boxes, page.height):
        x_min = min(c["x0"] for c in gr["colonne"])
        x_max = max(c["x1"] for c in gr["colonne"])
        for w in words:
            x, y = centro(w)
            if not (gr["top"] < y < gr["bottom"] and x_min <= x <= x_max):
                continue
            aule = codici_in(w["text"], noti)
            if not aule:
                continue
            b = box_minimo(boxes, x, y, max_w=gr["passo"] * 1.6, max_h=gr["alt"] * 12, min_h=gr["alt"] * 0.4)
            if b is None:  # nessun riquadro: consideriamo solo la fascia oraria della parola
                b = (x - 1, y - 1, x + 1, y + 1)
            occupati = [s for s in gr["slot"]
                        if min(b[3], s["y1"]) - max(b[1], s["y0"]) > 0.5 * (s["y1"] - s["y0"])
                        or s["y0"] <= y <= s["y1"] and b[3] - b[1] < 3]
            if not occupati:
                continue
            col = max(gr["colonne"], key=lambda c: min(b[2], c["x1"]) - max(b[0], c["x0"])
                      if b[2] - b[0] > 3 else -abs((c["x0"] + c["x1"]) / 2 - x))
            # testo della lezione: le altre parole dentro lo stesso riquadro
            if b[2] - b[0] > 3:
                dentro = [v for v in words if b[0] <= centro(v)[0] <= b[2] and b[1] <= centro(v)[1] <= b[3]]
            else:
                s0 = occupati[0]
                dentro = [v for v in words if col["x0"] <= centro(v)[0] <= col["x1"]
                          and s0["y0"] <= centro(v)[1] <= s0["y1"]]
            parti = [v["text"] for v in sorted(dentro, key=lambda v: (round(v["top"]), v["x0"]))
                     if not codici_in(v["text"], noti) and v["text"] not in "+-–/"]
            titolo = re.sub(r"\s+", " ", " ".join(parti)).strip(" -–:")[:90]
            for aula in aule:
                lezioni.append({"aula": aula, "giorno": col["giorno"], "da": occupati[0]["da"],
                                "a": occupati[-1]["a"], "corso": titolo})
    return lezioni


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
            if l["corso"] and l["corso"] not in uguale["corso"]:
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
