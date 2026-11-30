import numpy as np
import pandas as pd
import joblib

Q, K = 0.995, 5

feats = joblib.load("data/processed/prep.joblib")["features"]
iso = joblib.load("data/processed/anomalies_iso.joblib")["model"]
rf = joblib.load("data/processed/rul_rf.joblib")
tr = pd.read_parquet("data/processed/train.parquet")
va = pd.read_parquet("data/processed/val.parquet")
te = pd.read_parquet("data/processed/test.parquet")

DESC = {
    "setting_1": "réglage opérationnel 1", "setting_2": "réglage opérationnel 2",
    "T24": "température sortie compresseur BP", "T30": "température sortie compresseur HP",
    "T50": "température sortie turbine BP", "P15": "pression conduit de dérivation",
    "P30": "pression sortie compresseur HP", "Nf": "vitesse du ventilateur",
    "Nc": "vitesse du cœur", "Ps30": "pression statique sortie compresseur HP",
    "phi": "ratio carburant / Ps30", "NRf": "vitesse ventilateur corrigée",
    "NRc": "vitesse cœur corrigée", "BPR": "taux de dilution",
    "htBleed": "enthalpie de prélèvement", "W31": "prélèvement refroidissement turbine HP",
    "W32": "prélèvement refroidissement turbine BP",
}

def scorer(df):
    df = df.sort_values(["unit_id", "cycle"]).copy()
    df["anom"] = -iso.score_samples(df[feats].to_numpy())
    df["anom_s"] = df.groupby("unit_id")["anom"].transform(
        lambda s: s.rolling(10, min_periods=1).mean())
    return df

va, te = scorer(va), scorer(te)
seuil = np.quantile(va.loc[va["RUL"] > 125, "anom_s"], Q)

# Profil sain de référence
sain = tr.loc[tr["RUL"] > 125, feats]
mu, sd = sain.mean(), sain.std()

def diagnostic(unit):
    g = te[te["unit_id"] == unit].sort_values("cycle")
    dernier = g.iloc[[-1]]
    alerte = bool((g["anom_s"].tail(K) > seuil).all())
    rul_pred = rf.predict(dernier[feats].to_numpy())[0]
    arbres = np.array([t.predict(dernier[feats].to_numpy())[0] for t in rf.estimators_])
    z = (g.tail(10)[feats].mean() - mu) / sd
    top = z.abs().sort_values(ascending=False).head(3).index

    print(f"\n=== Moteur {unit} | cycle {int(dernier['cycle'].iloc[0])} ===")
    print(f"Alerte active : {'OUI' if alerte else 'non'}  "
          f"(score {dernier['anom_s'].iloc[0]:.3f} / seuil {seuil:.3f})")
    print(f"RUL estimée : {rul_pred:.0f} cycles (± {arbres.std():.0f})   "
          f"[vraie RUL : {int(dernier['RUL'].iloc[0])}]")
    print("Capteurs les plus écartés du comportement sain :")
    for c in top:
        sens = "↑ hausse" if z[c] > 0 else "↓ baisse"
        print(f"  - {c:8s} {sens} de {abs(z[c]):.1f} écarts-types  ({DESC[c]})")

last = te.groupby("unit_id").tail(1).sort_values("RUL")
ids = last["unit_id"].tolist()
for u in [ids[0], ids[1], ids[len(ids) // 2], ids[-1]]:
    diagnostic(u)