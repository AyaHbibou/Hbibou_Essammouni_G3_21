import json
import os
import sys
from datetime import datetime
from pathlib import Path
import joblib
from pydantic import BaseModel

racine = Path(__file__).resolve().parents[2]
os.chdir(racine)   # les chemins data/... sont relatifs à la racine du projet
sys.path.insert(0, str(racine / "src" / "agent"))
sys.path.insert(0, str(racine / "src" / "gmao"))

import pandas as pd
import uvicorn
from fastapi import FastAPI, HTTPException

from diagnostic import diagnostiquer
from gmao import connexion, creer_ordre
from planification import planifier

app = FastAPI(title="Agent de maintenance prédictive")
TEST = pd.read_parquet("data/processed/test.parquet")
planifier()   # crée la base et les colonnes de planification si besoin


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


def maj_statut(oid, statut, urgence=None):
    con = connexion()
    maintenant = datetime.now().isoformat(timespec="seconds")
    if urgence:
        con.execute("UPDATE ordres_travail SET statut=?, urgence=?, mis_a_jour_le=? WHERE id=?",
                    (statut, urgence, maintenant, oid))
    else:
        con.execute("UPDATE ordres_travail SET statut=?, mis_a_jour_le=? WHERE id=?",
                    (statut, maintenant, oid))
    con.commit()
    con.close()
    planifier()


@app.get("/moteurs/{unit_id}")
def moteur(unit_id: int):
    g = historique(unit_id)
    return {"unit_id": unit_id, "cycle_max": int(g["cycle"].max())}


@app.get("/moteurs/{unit_id}/diagnostic")
def diagnostic(unit_id: int, cycle: int | None = None):
    """Diagnostic en lecture seule, avec les mesures jusqu'au cycle demandé."""
    return diagnostiquer(historique(unit_id, cycle))


@app.post("/moteurs/{unit_id}/evaluer")
def evaluer(unit_id: int, cycle: int | None = None):
    """Diagnostique, crée ou met à jour l'ordre de travail si critique, puis replanifie."""
    d = diagnostiquer(historique(unit_id, cycle))
    oid, action = creer_ordre(d)
    if oid is not None:
        planifier()
    return {"diagnostic": d, "ordre_id": oid, "action": action}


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


@app.post("/ordres/{oid}/valider")
def valider(oid: int):
    """Un technicien confirme un ordre « à valider »."""
    if lire_ordre(oid)["statut"] != "à valider":
        raise HTTPException(409, "Cet ordre n'est pas en attente de validation")
    maj_statut(oid, "ouvert", urgence="urgente")
    return lire_ordre(oid)


@app.post("/ordres/{oid}/clore")
def clore(oid: int):
    lire_ordre(oid)
    maj_statut(oid, "clos")
    return lire_ordre(oid)

PREP = joblib.load("data/processed/prep.joblib")
SCALER, FEATS = PREP["scaler"], PREP["features"]
FLUX = {}   # unit_id -> mesures déjà reçues (en mémoire)
DERNIER = {}   # unit_id -> dernier diagnostic

class Mesure(BaseModel):
    unit_id: int
    cycle: int
    mesures: dict[str, float]   # mesures brutes d'un cycle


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

    d = diagnostiquer(historique_moteur)
    DERNIER[m.unit_id] = d      # 1. évaluer
    oid, action = creer_ordre(d)              # 2. ordre si critique
    if oid is not None:
        planifier()                           # 3. replanifier
    return {"diagnostic": d, "ordre_id": oid, "action": action}


@app.post("/reinitialiser")
def reinitialiser():
    """Vide l'historique reçu et les ordres (pour rejouer une démonstration)."""
    FLUX.clear()
    DERNIER.clear()
    con = connexion()
    con.execute("DELETE FROM ordres_travail")
    con.commit()
    con.close()
    return {"ok": True}

@app.get("/flux")
def etat_flux():
    """État en direct : dernier cycle reçu et dernier diagnostic de chaque moteur."""
    return [{"unit_id": u, "cycle": d["cycle"], "mesures": len(FLUX[u]),
             "niveau": d["niveau"], "confiance": d["confiance"],
             "rul_estimee": d["rul_estimee"], "rul_pessimiste": d["rul_pessimiste"]}
            for u, d in sorted(DERNIER.items())]
if __name__ == "__main__":
        uvicorn.run(app, host=os.getenv("API_HOST", "127.0.0.1"), port=8000)