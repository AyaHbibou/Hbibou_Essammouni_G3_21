import numpy as np
import pandas as pd
import joblib
from sklearn.ensemble import IsolationForest
from sklearn.metrics import roc_auc_score

feats = joblib.load("data/processed/prep.joblib")["features"]
tr = pd.read_parquet("data/processed/train.parquet")
va = pd.read_parquet("data/processed/val.parquet")
te = pd.read_parquet("data/processed/test.parquet")

# 1. Apprentissage sur le comportement sain uniquement
sain = tr[tr["RUL"] > 125]
iso = IsolationForest(n_estimators=200, random_state=42, n_jobs=-1)
iso.fit(sain[feats].to_numpy())

def scorer(df):
    df = df.sort_values(["unit_id", "cycle"]).copy()
    df["anom"] = -iso.score_samples(df[feats].to_numpy())  # plus haut = plus anormal
    df["anom_s"] = df.groupby("unit_id")["anom"].transform(
        lambda s: s.rolling(10, min_periods=1).mean())      # lissage du score
    return df

va, te = scorer(va), scorer(te)

# 2. Seuil : 99e centile des scores sur la partie saine de la VALIDATION
seuil = np.quantile(va.loc[va["RUL"] > 125, "anom_s"], 0.99)
print(f"Seuil d'alerte : {seuil:.4f}")

# 3. Le score sépare-t-il sain et dégradé ? (AUC sur le TEST)
m = (te["RUL"] <= 30) | (te["RUL"] > 125)
auc = roc_auc_score(te.loc[m, "RUL"] <= 30, te.loc[m, "anom_s"])
print(f"AUC sain (RUL>125) vs dégradé (RUL<=30) : {auc:.3f}")

# 4. Taux d'alerte au dernier cycle de chaque moteur de test
last = te.groupby("unit_id").tail(1).copy()
last["alerte"] = last["anom_s"] > seuil
last["groupe"] = pd.cut(last["RUL"], [-1, 30, 100, 10_000],
                        labels=["RUL<=30", "30<RUL<=100", "RUL>100"])
print(last.groupby("groupe", observed=True)["alerte"].agg(["mean", "count"]).round(2))

# 5. Délai de détection sur les moteurs de VALIDATION (trajectoires complètes)
premiere = va[va["anom_s"] > seuil].groupby("unit_id").first()["RUL"]
n = va["unit_id"].nunique()
print(f"Moteurs avec alerte : {len(premiere)}/{n}")
print(f"RUL médiane à la première alerte : {premiere.median():.0f} cycles avant la panne")
print(f"Fausses alertes précoces (RUL>125) : {(premiere > 125).sum()}/{n}")

joblib.dump({"model": iso, "features": feats, "seuil": seuil}, "data/processed/anomalies_iso.joblib")