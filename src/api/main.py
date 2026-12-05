import json
import os
import sys
from pathlib import Path

racine = Path(__file__).resolve().parents[2]
os.chdir(racine)   # les chemins data/... sont relatifs à la racine du projet
sys.path.insert(0, str(racine / "src" / "agent"))
sys.path.insert(0, str(racine / "src" / "gmao"))

import joblib
import pandas as pd
import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from diagnostic import CAPTEURS, SEUIL, diagnostiquer, feats, iso, mu, sd
from gmao import (DecisionImpossible, OrdreIntrouvable, connexion, creer_ordre,
                  decider, journal)
from planification import planifier

app = FastAPI(title="Agent de maintenance prédictive")
TEST = pd.read_parquet("data/processed/test.parquet")
PREP = joblib.load("data/processed/prep.joblib")
SCALER, FEATS = PREP["scaler"], PREP["features"]
FLUX = {}      # unit_id -> mesures déjà reçues (en mémoire)
DERNIER = {}   # unit_id -> dernier diagnostic
planifier()    # crée la base et les colonnes de planification si besoin


class Mesure(BaseModel):
    unit_id: int
    cycle: int
    mesures: dict[str, float]   # mesures brutes d'un cycle


class Decision(BaseModel):
    auteur: str
    motif: str | None = None


def historique(unit_id, cycle=None):
    g = TEST[TEST["unit_id"] == unit_id]
    if g.empty:
        raise HTTPException(404, f"Moteur {unit_id} inconnu")
    if cycle is not None:
        g = g[g["cycle"] <= cycle]
        if g.empty:
            raise HTTPException(400, "Aucune mesure avant ce cycle")
    return g


def ordre_en_dict(row):
    o = dict(row)
    o["causes"] = json.loads(o["causes"])
    o["pieces"] = json.loads(o["pieces"])
    return o


def lire_ordre(oid):
    con = connexion()
    row = con.execute("SELECT * FROM ordres_travail WHERE id = ?", (oid,)).fetchone()
    con.close()
    if row is None:
        raise HTTPException(404, f"Ordre {oid} introuvable")
    return ordre_en_dict(row)


def donnees_courbes(g):
    """Écart de chaque capteur au comportement sain (en écarts-types) et score d'anomalie lissé."""
    g = g.sort_values("cycle")
    z = (g[feats] - mu) / sd
    anomalie = pd.Series(-iso.score_samples(g[feats].to_numpy()))
    lisse = anomalie.rolling(10, min_periods=1).mean()
    return {"cycles": g["cycle"].astype(int).tolist(),
            "capteurs": {c: [round(float(v), 3) for v in z[c]] for c in CAPTEURS},
            "score_anomalie": [round(float(v), 4) for v in lisse],
            "seuil": round(float(SEUIL), 4)}


def appliquer_decision(oid, decision, corps):
    try:
        decider(oid, decision, corps.auteur, corps.motif)
    except OrdreIntrouvable as e:
        raise HTTPException(404, str(e))
    except DecisionImpossible as e:
        raise HTTPException(409, str(e))
    planifier()
    return lire_ordre(oid)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/moteurs/{unit_id}")
def moteur(unit_id: int):
    g = historique(unit_id)
    return {"unit_id": unit_id, "cycle_max": int(g["cycle"].max())}


@app.get("/moteurs/{unit_id}/diagnostic")
def diagnostic(unit_id: int, cycle: int | None = None):
    """Diagnostic en lecture seule, avec les mesures jusqu'au cycle demandé."""
    return diagnostiquer(historique(unit_id, cycle))


@app.get("/moteurs/{unit_id}/courbes")
def courbes_moteur(unit_id: int, cycle: int | None = None):
    """Courbes d'un moteur du jeu de test, jusqu'au cycle demandé."""
    return donnees_courbes(historique(unit_id, cycle))


@app.post("/moteurs/{unit_id}/evaluer")
def evaluer(unit_id: int, cycle: int | None = None):
    """Diagnostique, propose un ordre si critique, puis replanifie."""
    d = diagnostiquer(historique(unit_id, cycle))
    oid, action = creer_ordre(d)
    if oid is not None:
        planifier()
    return {"diagnostic": d, "ordre_id": oid, "action": action}


@app.post("/mesures")
def recevoir(m: Mesure):
    """Reçoit UNE mesure, évalue le moteur, agit si besoin."""
    manquants = [c for c in FEATS if c not in m.mesures]
    if manquants:
        raise HTTPException(422, f"Capteurs manquants : {manquants}")

    brut = pd.DataFrame([[m.mesures[c] for c in FEATS]], columns=FEATS)
    ligne = pd.DataFrame(SCALER.transform(brut), columns=FEATS)
    ligne.insert(0, "cycle", m.cycle)
    ligne.insert(0, "unit_id", m.unit_id)

    FLUX.setdefault(m.unit_id, []).append(ligne)
    historique_moteur = pd.concat(FLUX[m.unit_id], ignore_index=True)

    d = diagnostiquer(historique_moteur)      # 1. évaluer
    DERNIER[m.unit_id] = d
    oid, action = creer_ordre(d)              # 2. proposer un ordre si critique
    if oid is not None:
        planifier()                           # 3. replanifier
    return {"diagnostic": d, "ordre_id": oid, "action": action}


@app.get("/flux")
def etat_flux():
    """État en direct : dernier cycle et dernier diagnostic de chaque moteur."""
    return [{"unit_id": u, "cycle": d["cycle"], "mesures": len(FLUX[u]),
             "niveau": d["niveau"], "confiance": d["confiance"],
             "rul_estimee": d["rul_estimee"], "rul_pessimiste": d["rul_pessimiste"]}
            for u, d in sorted(DERNIER.items())]


@app.get("/flux/{unit_id}/courbes")
def courbes_flux(unit_id: int):
    """Courbes d'un moteur à partir des mesures reçues en direct."""
    if unit_id not in FLUX:
        raise HTTPException(404, f"Aucune mesure reçue pour le moteur {unit_id}")
    return donnees_courbes(pd.concat(FLUX[unit_id], ignore_index=True))


@app.post("/reinitialiser")
def reinitialiser():
    """Vide l'historique reçu, les ordres et le journal (pour rejouer une démonstration)."""
    FLUX.clear()
    DERNIER.clear()
    con = connexion()
    con.execute("DELETE FROM ordres_travail")
    con.execute("DELETE FROM decisions")
    con.commit()
    con.close()
    return {"ok": True}


@app.get("/ordres")
def ordres(statut: str | None = None):
    con = connexion()
    requete, params = "SELECT * FROM ordres_travail", ()
    if statut:
        requete += " WHERE statut = ?"
        params = (statut,)
    rows = con.execute(requete + " ORDER BY creneau, rul_pessimiste", params).fetchall()
    con.close()
    return [ordre_en_dict(r) for r in rows]


@app.get("/ordres/{oid}")
def ordre(oid: int):
    return lire_ordre(oid)


@app.get("/ordres/{oid}/journal")
def journal_ordre(oid: int):
    lire_ordre(oid)
    return journal(oid=oid)


@app.get("/journal")
def journal_global(limite: int = 100):
    return journal(limite=limite)


@app.post("/ordres/{oid}/valider")
def valider(oid: int, corps: Decision):
    """Un technicien confirme un ordre « à valider »."""
    return appliquer_decision(oid, "valider", corps)


@app.post("/ordres/{oid}/refuser")
def refuser(oid: int, corps: Decision):
    """Un technicien refuse un ordre « à valider » (motif obligatoire)."""
    return appliquer_decision(oid, "refuser", corps)


@app.post("/ordres/{oid}/clore")
def clore(oid: int, corps: Decision):
    """Un technicien clôt un ordre validé, une fois l'intervention faite."""
    return appliquer_decision(oid, "clore", corps)


if __name__ == "__main__":
    uvicorn.run(app, host=os.getenv("API_HOST", "127.0.0.1"), port=8000)
