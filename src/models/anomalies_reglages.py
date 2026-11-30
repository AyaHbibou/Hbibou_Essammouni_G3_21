import numpy as np
import pandas as pd
import joblib

d = joblib.load("data/processed/anomalies_iso.joblib")
iso, feats = d["model"], d["features"]
va = pd.read_parquet("data/processed/val.parquet")
te = pd.read_parquet("data/processed/test.parquet")

def scorer(df):
    df = df.sort_values(["unit_id", "cycle"]).copy()
    df["anom"] = -iso.score_samples(df[feats].to_numpy())
    df["anom_s"] = df.groupby("unit_id")["anom"].transform(
        lambda s: s.rolling(10, min_periods=1).mean())
    return df

va, te = scorer(va), scorer(te)

def premiere_alerte(df, seuil, k):
    res = {}
    for u, g in df.groupby("unit_id"):
        flag = (g["anom_s"] > seuil).astype(int)
        run = flag.rolling(k, min_periods=k).sum() == k
        if run.any():
            res[u] = g.loc[run, "RUL"].iloc[0]
    return pd.Series(res, dtype=float)

def bilan(df, seuil, k):
    p = premiere_alerte(df, seuil, k)
    n = df["unit_id"].nunique()
    faux = int((p > 125).sum())
    valides = p[p <= 125]
    med = valides.median() if len(valides) else float("nan")
    return f"{len(p):3d}/{n:<3d} faux={faux:2d} med={med:5.0f}"

sains_val = va.loc[va["RUL"] > 125, "anom_s"]
print(f"{'quantile':>9s} {'k':>3s} | {'VALIDATION':^26s} | {'TEST':^26s}")
for q in (0.99, 0.995, 0.999):
    seuil = np.quantile(sains_val, q)
    for k in (1, 3, 5, 10):
        print(f"{q:9.3f} {k:3d} | {bilan(va, seuil, k):26s} | {bilan(te, seuil, k):26s}")