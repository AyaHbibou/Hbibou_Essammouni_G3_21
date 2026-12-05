import sys
from pathlib import Path

racine = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(racine / "src" / "gmao"))

import pandas as pd
from gmao import connexion

# --- Planning de production SIMULÉ (hypothèses à justifier dans le rapport) ---
PERIODE = 5      # chaque machine a une fenêtre d'arrêt tous les 5 cycles
DUREE = 1        # durée d'une intervention (en cycles)
CAPACITE = 3     # interventions que l'atelier absorbe par créneau
HORIZON = 60     # on ne planifie pas au-delà de 60 cycles


def fenetres(unit_id):
    """Créneaux (en cycles à partir de maintenant) où la machine peut être arrêtée."""
    return [c for c in range(HORIZON + 1) if (c + unit_id) % PERIODE == 0]


def planifier():
    con = connexion()
    colonnes = [r["name"] for r in con.execute("PRAGMA table_info(ordres_travail)")]
    for col, typ in [("creneau", "INTEGER"), ("planification", "TEXT")]:
        if col not in colonnes:
            con.execute(f"ALTER TABLE ordres_travail ADD COLUMN {col} {typ}")

    con.execute("UPDATE ordres_travail SET creneau = NULL, planification = NULL "
                "WHERE statut IN ('clos', 'refusé')")
    ordres = con.execute("""SELECT id, unit_id, statut, rul_pessimiste FROM ordres_travail
                            WHERE statut IN ('à valider', 'validé')
                            ORDER BY rul_pessimiste, id""").fetchall()
    charge = {}   # créneau -> nombre d'interventions déjà placées

    for o in ordres:
        echeance = o["rul_pessimiste"]
        choix = None
        for c in fenetres(o["unit_id"]):
            if c + DUREE > echeance:      # l'intervention doit finir avant l'échéance
                break
            if charge.get(c, 0) < CAPACITE:
                choix = c
                break

        if choix is None:
            creneau, plan = 0, "arrêt d'urgence immédiat"
        else:
            creneau, plan = choix, "planifié"
            if o["statut"] == "à valider":
                plan += " (sous réserve de validation)"
        charge[creneau] = charge.get(creneau, 0) + 1
        con.execute("UPDATE ordres_travail SET creneau=?, planification=? WHERE id=?",
                    (creneau, plan, o["id"]))

    con.commit()
    df = pd.read_sql_query("""SELECT id, unit_id, statut, rul_pessimiste AS echeance,
                              creneau, planification FROM ordres_travail
                              ORDER BY creneau, rul_pessimiste""", con)
    con.close()
    return df


if __name__ == "__main__":
    df = planifier()
    print(df.to_string(index=False))
    print("\nBilan :")
    print(df["planification"].str.split(" \\(").str[0].value_counts().to_string())
    print("\nCharge par créneau :")
    print(df.groupby("creneau").size().to_string())
