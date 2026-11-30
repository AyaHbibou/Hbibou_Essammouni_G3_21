import sys
from pathlib import Path

racine = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(racine / "src" / "agent"))
sys.path.insert(0, str(racine / "src" / "gmao"))

import pandas as pd
from diagnostic import diagnostiquer
from gmao import creer_ordre, connexion

te = pd.read_parquet("data/processed/test.parquet")

resume = {"créé": 0, "mis à jour": 0}
for unit, g in te.groupby("unit_id"):
    d = diagnostiquer(g)
    oid, action = creer_ordre(d)
    if action in resume:
        resume[action] += 1

print("Ordres :", resume)

con = connexion()
df = pd.read_sql_query("""SELECT id, unit_id, urgence, statut, rul_estimee,
                          rul_pessimiste FROM ordres_travail ORDER BY rul_pessimiste""", con)
print(df.to_string(index=False))

print("\nExemple d'ordre complet :")
ex = con.execute("SELECT * FROM ordres_travail ORDER BY rul_pessimiste LIMIT 1").fetchone()
for k in ex.keys():
    print(f"  {k:16s} {ex[k]}")
con.close()