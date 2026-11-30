import argparse
import time

import pandas as pd
import requests

API = "http://127.0.0.1:8000"
META = ["unit_id", "cycle", "RUL", "dataset", "split"]

p = argparse.ArgumentParser()
p.add_argument("--moteurs", type=int, nargs="+", default=[34, 31, 19, 25])
p.add_argument("--pause", type=float, default=0.05, help="secondes entre deux mesures")
p.add_argument("--reset", action="store_true", help="repartir d'une base vide")
args = p.parse_args()

df = pd.read_parquet("data/raw/fd001_test.parquet").sort_values(["unit_id", "cycle"])
capteurs = [c for c in df.columns if c not in META]
flux = {u: df[df["unit_id"] == u].reset_index(drop=True) for u in args.moteurs}

if args.reset:
    requests.post(f"{API}/reinitialiser", timeout=30).raise_for_status()

dernier_etat = {}
for t in range(max(len(g) for g in flux.values())):
    for u, g in flux.items():                     # tous les moteurs, cycle par cycle
        if t >= len(g):
            continue
        ligne = g.iloc[t]
        envoi = {"unit_id": int(u), "cycle": int(ligne["cycle"]),
                 "mesures": {c: float(ligne[c]) for c in capteurs}}   # la RUL n'est PAS envoyée
        r = requests.post(f"{API}/mesures", json=envoi, timeout=60)
        r.raise_for_status()
        res = r.json()
        d = res["diagnostic"]

        etat = (d["niveau"], d["confiance"])
        if dernier_etat.get(u) != etat:           # on n'affiche que les changements d'état
            dernier_etat[u] = etat
            causes = ", ".join(c["capteur"] for c in d["causes"])
            ordre = f" | ordre {res['action']} n°{res['ordre_id']}" if res["ordre_id"] else ""
            print(f"cycle {d['cycle']:3d} | moteur {u:3d} | {d['niveau']:13s} "
                  f"{d['confiance'] or '':11s} | RUL {d['rul_estimee']:3d} ± {d['rul_incertitude']:2d} "
                  f"(pessimiste {d['rul_pessimiste']:3d}) | vraie RUL {int(ligne['RUL']):3d} "
                  f"| {causes}{ordre}")
        time.sleep(args.pause)

ordres = requests.get(f"{API}/ordres", timeout=30).json()
print(f"\nFin du flux. Ordres en base : {len(ordres)}")