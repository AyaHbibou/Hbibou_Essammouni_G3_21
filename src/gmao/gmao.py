import json
import os
import sqlite3
from datetime import datetime

DB = os.getenv("GMAO_DB", "data/gmao.db")
DELAI_REEXAMEN = 10   # cycles pendant lesquels un ordre refusé n'est pas re-proposé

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

# Décisions humaines : action -> (statut exigé avant, statut après, libellé du journal)
DECISIONS = {
    "valider": ("à valider", "validé", "validation"),
    "refuser": ("à valider", "refusé", "refus"),
    "clore": ("validé", "clos", "clôture"),
}


class OrdreIntrouvable(Exception):
    pass


class DecisionImpossible(Exception):
    pass


def _maintenant():
    return datetime.now().isoformat(timespec="seconds")


def connexion():
    os.makedirs(os.path.dirname(DB) or ".", exist_ok=True)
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
    con.execute("""
        CREATE TABLE IF NOT EXISTS decisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ordre_id INTEGER NOT NULL,
            unit_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            auteur TEXT NOT NULL,
            motif TEXT,
            cycle INTEGER,
            cree_le TEXT NOT NULL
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


def _journaliser(con, oid, unit_id, action, auteur, motif, cycle):
    con.execute("""INSERT INTO decisions (ordre_id, unit_id, action, auteur, motif, cycle, cree_le)
                   VALUES (?,?,?,?,?,?,?)""",
                (oid, unit_id, action, auteur, motif, cycle, _maintenant()))


def creer_ordre(d):
    """Crée (ou met à jour) l'ordre d'un moteur au niveau critique.
    Tout nouvel ordre est PROPOSÉ à l'état « à valider » : seul un humain peut le valider.
    Renvoie (id, 'créé' | 'mis à jour'), ou (None, raison) si aucun ordre n'est créé."""
    if d["niveau"] != "critique":
        return None, "aucun ordre (niveau non critique)"

    urgence = "urgente" if d.get("confiance") == "confirmée" else "haute"
    composants, pieces = _pieces(d)
    maintenant = _maintenant()

    con = connexion()
    try:
        existant = con.execute(
            "SELECT id, urgence FROM ordres_travail "
            "WHERE unit_id = ? AND statut IN ('à valider', 'validé')",
            (d["unit_id"],)).fetchone()

        if existant is None:
            refus = con.execute(
                "SELECT cycle FROM ordres_travail WHERE unit_id = ? AND statut = 'refusé' "
                "ORDER BY id DESC LIMIT 1", (d["unit_id"],)).fetchone()
            if refus is not None and d["cycle"] - refus["cycle"] < DELAI_REEXAMEN:
                return None, "aucun ordre (refus récent du technicien)"

        commun = (d["cycle"], d["niveau"], d.get("confiance"))
        mesures = (d["rul_estimee"], d["rul_incertitude"], d["rul_pessimiste"],
                   d["score_anomalie"], _diagnostic_texte(d),
                   json.dumps(d["causes"], ensure_ascii=False),
                   json.dumps({"composants": composants, "pieces": pieces}, ensure_ascii=False))

        if existant:
            if existant["urgence"] == "urgente":
                urgence = "urgente"          # l'urgence ne redescend pas
            con.execute("""UPDATE ordres_travail SET cycle=?, niveau=?, confiance=?, urgence=?,
                           rul_estimee=?, rul_incertitude=?, rul_pessimiste=?, score_anomalie=?,
                           diagnostic=?, causes=?, pieces=?, mis_a_jour_le=? WHERE id=?""",
                        commun + (urgence,) + mesures + (maintenant, existant["id"]))
            oid, action = existant["id"], "mis à jour"
        else:
            cur = con.execute("""INSERT INTO ordres_travail (unit_id, cycle, niveau, confiance,
                                 urgence, statut, rul_estimee, rul_incertitude, rul_pessimiste,
                                 score_anomalie, diagnostic, causes, pieces, cree_le, mis_a_jour_le)
                                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                              (d["unit_id"],) + commun + (urgence, "à valider") + mesures
                              + (maintenant, maintenant))
            oid, action = cur.lastrowid, "créé"
            _journaliser(con, oid, d["unit_id"], "création", "agent",
                         f"niveau critique ({d.get('confiance')})", d["cycle"])
        con.commit()
        return oid, action
    finally:
        con.close()


def decider(oid, decision, auteur, motif=None):
    """Décision d'un humain : 'valider', 'refuser' ou 'clore'. Enregistrée dans le journal."""
    auteur = (auteur or "").strip()
    motif = (motif or "").strip() or None
    if decision not in DECISIONS:
        raise DecisionImpossible(f"Décision inconnue : {decision}")
    if not auteur:
        raise DecisionImpossible("Le nom du technicien est obligatoire.")

    avant, apres, libelle = DECISIONS[decision]
    con = connexion()
    try:
        o = con.execute("SELECT id, unit_id, statut, cycle FROM ordres_travail WHERE id = ?",
                        (oid,)).fetchone()
        if o is None:
            raise OrdreIntrouvable(f"Ordre {oid} introuvable")
        if o["statut"] != avant:
            raise DecisionImpossible(
                f"Impossible de {decision} un ordre au statut « {o['statut']} » "
                f"(statut attendu : « {avant} »).")
        if decision == "refuser" and not motif:
            raise DecisionImpossible("Un refus doit être justifié : motif obligatoire.")

        con.execute("UPDATE ordres_travail SET statut = ?, mis_a_jour_le = ? WHERE id = ?",
                    (apres, _maintenant(), oid))
        _journaliser(con, oid, o["unit_id"], libelle, auteur, motif, o["cycle"])
        con.commit()
    finally:
        con.close()


def journal(oid=None, limite=200):
    """Journal des décisions : celui d'un ordre (du plus ancien au plus récent) ou tous les derniers."""
    con = connexion()
    try:
        if oid is None:
            rows = con.execute("SELECT * FROM decisions ORDER BY id DESC LIMIT ?",
                               (limite,)).fetchall()
        else:
            rows = con.execute("SELECT * FROM decisions WHERE ordre_id = ? ORDER BY id",
                               (oid,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()
