import json
import sqlite3
from datetime import datetime
import os

DB = os.getenv("GMAO_DB", "data/gmao.db")

# Catalogue SIMULÉ : capteur en cause -> composant suspecté -> pièces proposées.
# À faire valider par un expert maintenance avant tout usage réel.
COMPOSANTS = {
    "Ps30": "compresseur HP", "P30": "compresseur HP", "phi": "compresseur HP",
    "T30": "compresseur HP", "T24": "compresseur BP",
    "T50": "turbine BP", "W32": "turbine BP", "W31": "turbine HP",
    "Nf": "ventilateur", "NRf": "ventilateur", "BPR": "ventilateur", "P15": "ventilateur",
    "Nc": "arbre cœur", "NRc": "arbre cœur", "htBleed": "vanne de prélèvement",
}
PIECES = {
    "compresseur HP": ["jeu d'aubes compresseur HP", "joints d'étanchéité compresseur"],
    "compresseur BP": ["jeu d'aubes compresseur BP"],
    "turbine BP": ["aubes turbine BP", "joints turbine"],
    "turbine HP": ["aubes turbine HP", "circuit de refroidissement"],
    "ventilateur": ["roulements ventilateur", "aubes de soufflante"],
    "arbre cœur": ["roulements d'arbre", "palier"],
    "vanne de prélèvement": ["vanne de prélèvement", "joints de vanne"],
}


def connexion():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.execute("""
        CREATE TABLE IF NOT EXISTS ordres_travail (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            unit_id INTEGER NOT NULL,
            cycle INTEGER NOT NULL,
            niveau TEXT NOT NULL,
            confiance TEXT,
            urgence TEXT NOT NULL,
            statut TEXT NOT NULL,
            rul_estimee INTEGER,
            rul_incertitude INTEGER,
            rul_pessimiste INTEGER,
            score_anomalie REAL,
            diagnostic TEXT,
            causes TEXT,
            pieces TEXT,
            cree_le TEXT NOT NULL,
            mis_a_jour_le TEXT NOT NULL
        )""")
    return con


def _diagnostic_texte(d):
    causes = " ; ".join(
        f"{c['capteur']} en {c['sens']} de {abs(c['ecart_sigma'])} écarts-types ({c['description']})"
        for c in d["causes"])
    return (f"Moteur {d['unit_id']} au cycle {d['cycle']} : RUL estimée {d['rul_estimee']} "
            f"± {d['rul_incertitude']} cycles (borne pessimiste {d['rul_pessimiste']}), "
            f"score d'anomalie {d['score_anomalie']}. Dérives observées : {causes}.")


def _pieces(d):
    composants = []
    for c in d["causes"]:
        comp = COMPOSANTS.get(c["capteur"])
        if comp and comp not in composants:
            composants.append(comp)
    pieces = []
    for comp in composants:
        pieces += [p for p in PIECES[comp] if p not in pieces]
    return composants, pieces


def creer_ordre(d):
    """Crée (ou met à jour) l'ordre de travail d'un moteur au niveau critique.
    d = dictionnaire renvoyé par diagnostiquer(). Renvoie (id, 'créé' | 'mis à jour')."""
    if d["niveau"] != "critique":
        return None, "aucun ordre (niveau non critique)"

    confirme = d["confiance"] == "confirmée"
    urgence = "urgente" if confirme else "haute"
    statut = "ouvert" if confirme else "à valider"
    composants, pieces = _pieces(d)
    maintenant = datetime.now().isoformat(timespec="seconds")

    con = connexion()
    existant = con.execute(
        "SELECT id, statut FROM ordres_travail WHERE unit_id = ? AND statut != 'clos'",
        (d["unit_id"],)).fetchone()
    
    if existant and existant["statut"] == "ouvert":
        urgence, statut = "urgente", "ouvert"   # un ordre confirmé ne redescend pas

    valeurs = (d["cycle"], d["niveau"], d["confiance"], urgence, statut,
               d["rul_estimee"], d["rul_incertitude"], d["rul_pessimiste"],
               d["score_anomalie"], _diagnostic_texte(d),
               json.dumps(d["causes"], ensure_ascii=False),
               json.dumps({"composants": composants, "pieces": pieces}, ensure_ascii=False))

    if existant:
        con.execute("""UPDATE ordres_travail SET cycle=?, niveau=?, confiance=?, urgence=?,
                       statut=?, rul_estimee=?, rul_incertitude=?, rul_pessimiste=?,
                       score_anomalie=?, diagnostic=?, causes=?, pieces=?, mis_a_jour_le=?
                       WHERE id=?""", valeurs + (maintenant, existant["id"]))
        oid, action = existant["id"], "mis à jour"
    else:
        cur = con.execute("""INSERT INTO ordres_travail (unit_id, cycle, niveau, confiance,
                       urgence, statut, rul_estimee, rul_incertitude, rul_pessimiste,
                       score_anomalie, diagnostic, causes, pieces, cree_le, mis_a_jour_le)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                          (d["unit_id"],) + valeurs + (maintenant, maintenant))
        oid, action = cur.lastrowid, "créé"
    con.commit()
    con.close()
    return oid, action