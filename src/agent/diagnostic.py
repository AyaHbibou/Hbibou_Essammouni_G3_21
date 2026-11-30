import numpy as np
import pandas as pd
import joblib

Q, K = 0.995, 5          # réglages retenus pour les alertes
SEUIL_CRITIQUE = 30      # RUL pessimiste (cycles) : intervention urgente
SEUIL_AVERT = 50         # RUL pessimiste (cycles) : surveillance renforcée
W_RUL = 5                # nombre de derniers cycles utilisés pour lisser la RUL
feats = joblib.load("data/processed/prep.joblib")["features"]
iso = joblib.load("data/processed/anomalies_iso.joblib")["model"]
rf = joblib.load("data/processed/rul_rf.joblib")

DESC = {
    "T24": "température sortie compresseur BP", "T30": "température sortie compresseur HP",
    "T50": "température sortie turbine BP", "P15": "pression conduit de dérivation",
    "P30": "pression sortie compresseur HP", "Nf": "vitesse du ventilateur",
    "Nc": "vitesse du cœur", "Ps30": "pression statique sortie compresseur HP",
    "phi": "ratio carburant / Ps30", "NRf": "vitesse ventilateur corrigée",
    "NRc": "vitesse cœur corrigée", "BPR": "taux de dilution",
    "htBleed": "enthalpie de prélèvement", "W31": "prélèvement refroidissement turbine HP",
    "W32": "prélèvement refroidissement turbine BP",
}
CAPTEURS = [c for c in feats if c in DESC]   # on exclut les réglages (setting_1/2)

# Profil sain (train, RUL > 125) et seuil d'alerte (validation saine)
tr = pd.read_parquet("data/processed/train.parquet")
sain = tr.loc[tr["RUL"] > 125, feats]
mu, sd = sain.mean(), sain.std()

va = pd.read_parquet("data/processed/val.parquet").sort_values(["unit_id", "cycle"])
va["anom"] = -iso.score_samples(va[feats].to_numpy())
va["anom_s"] = va.groupby("unit_id")["anom"].transform(lambda s: s.rolling(10, min_periods=1).mean())
SEUIL = float(np.quantile(va.loc[va["RUL"] > 125, "anom_s"], Q))


def diagnostiquer(g):
    """g : historique (mesures normalisées) d'UN moteur. Renvoie le diagnostic."""
    g = g.sort_values("cycle").copy()
    g["anom"] = -iso.score_samples(g[feats].to_numpy())
    g["anom_s"] = g["anom"].rolling(10, min_periods=1).mean()
    alerte = bool((g["anom_s"].tail(K) > SEUIL).all())

    x = g.tail(W_RUL)[feats].to_numpy()
    arbres = np.stack([t.predict(x) for t in rf.estimators_])   # (arbres, cycles)
    n = arbres.shape[1]
    # moyenne des n derniers cycles, recalée sur le dernier (la RUL baisse de 1 par cycle)
    rul = max(float(arbres.mean() - (n - 1) / 2), 0.0)
    sigma = float(arbres.std(axis=0).mean())
    rul_pess = max(rul - 2 * sigma, 0.0)      # borne pessimiste

    z = ((g.tail(10)[feats].mean() - mu) / sd)[CAPTEURS]
    causes = [{"capteur": c, "ecart_sigma": round(float(z[c]), 1),
               "sens": "hausse" if z[c] > 0 else "baisse", "description": DESC[c]}
              for c in z.abs().sort_values(ascending=False).head(3).index]

    if rul_pess <= SEUIL_CRITIQUE:
        niveau = "critique"
        confiance = "confirmée" if alerte else "à confirmer"
    elif alerte or rul_pess <= SEUIL_AVERT:
        niveau, confiance = "avertissement", None
    else:
        niveau, confiance = "normal", None

    return {"unit_id": int(g["unit_id"].iloc[0]), "cycle": int(g["cycle"].iloc[-1]),
            "alerte": alerte, "score_anomalie": round(float(g["anom_s"].iloc[-1]), 3),
            "rul_estimee": round(rul), "rul_incertitude": round(sigma),
            "rul_pessimiste": round(rul_pess), "niveau": niveau,
            "confiance": confiance, "causes": causes}