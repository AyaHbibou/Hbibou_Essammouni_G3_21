import json
import pandas as pd
from diagnostic import diagnostiquer

te = pd.read_parquet("data/processed/test.parquet")

lignes = []
for unit, g in te.groupby("unit_id"):
    d = diagnostiquer(g)
    d["rul_vraie"] = int(g.sort_values("cycle")["RUL"].iloc[-1])
    lignes.append(d)
res = pd.DataFrame(lignes)

res["groupe"] = pd.cut(res["rul_vraie"], [-1, 30, 100, 10_000],
                       labels=["RUL<=30", "30<RUL<=100", "RUL>100"])
print(pd.crosstab(res["groupe"], res["niveau"]))

crit = res[res["niveau"] == "critique"].sort_values("rul_vraie").iloc[0]
exemple = {k: (v.item() if hasattr(v, "item") else v) for k, v in crit.items()
           if k not in ("groupe", "causes")}
exemple["causes"] = crit["causes"]
print("\nExemple de diagnostic transmis à la GMAO :")
print(json.dumps(exemple, indent=2, ensure_ascii=False))

res["tranche"] = pd.cut(res["rul_vraie"], [-1, 30, 50, 75, 100, 10_000],
                        labels=["0-30", "31-50", "51-75", "76-100", ">100"])
print("\nDécision selon la vraie RUL (tranches fines) :")
print(pd.crosstab(res["tranche"], res["niveau"]))

print("\nMoteurs proches de la panne NON classés critique :")
print(res[(res["rul_vraie"] <= 30) & (res["niveau"] != "critique")]
      [["unit_id", "rul_vraie", "rul_estimee", "rul_incertitude", "alerte", "niveau"]])