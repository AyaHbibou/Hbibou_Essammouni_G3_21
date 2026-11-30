import numpy as np
import pandas as pd
from diagnostic import feats, iso, rf, SEUIL, K

def preparer(path):
    df = pd.read_parquet(path).sort_values(["unit_id", "cycle"]).reset_index(drop=True)
    X = df[feats].to_numpy()
    df["anom_s"] = (pd.Series(-iso.score_samples(X)).groupby(df["unit_id"])
                    .transform(lambda s: s.rolling(10, min_periods=1).mean()))
    flag = (df["anom_s"] > SEUIL).astype(int)
    df["alerte"] = (flag.groupby(df["unit_id"])
                    .transform(lambda s: s.rolling(K, min_periods=K).sum() == K)).astype(bool)
    arbres = np.stack([t.predict(X) for t in rf.estimators_])
    df["rul_est"] = arbres.mean(axis=0)
    df["rul_pess"] = np.maximum(df["rul_est"] - 2 * arbres.std(axis=0), 0)
    return df

def niveaux(df, regle):
    a, p = df["alerte"], df["rul_pess"]
    if regle.startswith("R1"):
        crit = a & (p <= 30)
    elif regle.startswith("R2"):
        crit = p <= 30
    else:  # R3 : RUL pessimiste <= 30 pendant 3 cycles consécutifs
        crit = ((p <= 30).astype(int).groupby(df["unit_id"])
                .transform(lambda s: s.rolling(3, min_periods=3).sum() == 3))
    avert = ~crit & (a | (p <= 50))
    return np.where(crit, "critique", np.where(avert, "avertissement", "normal"))

va = preparer("data/processed/val.parquet")
te = preparer("data/processed/test.parquet")

for regle in ("R1 (alerte ET RUL pessimiste <= 30)",
              "R2 (RUL pessimiste <= 30 suffit)",
              "R3 (RUL pessimiste <= 30 sur 3 cycles)"):

    te["niveau"] = niveaux(te, regle)
    last = te.groupby("unit_id").tail(1).copy()
    last["tranche"] = pd.cut(last["RUL"], [-1, 30, 50, 75, 100, 10_000],
                             labels=["0-30", "31-50", "51-75", "76-100", ">100"])
    print("TEST, dernier cycle :")
    print(pd.crosstab(last["tranche"], last["niveau"]))

    va["niveau"] = niveaux(va, regle)
    crit = va[va["niveau"] == "critique"].groupby("unit_id").first()["RUL"]
    n = va["unit_id"].nunique()
    print(f"VALIDATION, trajectoires : {len(crit)}/{n} moteurs passent en critique, "
          f"RUL médiane au premier critique = {crit.median():.0f}, "
          f"déclenchés avec RUL > 100 : {(crit > 100).sum()}")