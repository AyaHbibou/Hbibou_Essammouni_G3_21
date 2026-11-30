import numpy as np
import pandas as pd
import joblib
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_squared_error, mean_absolute_error

prep = joblib.load("data/processed/prep.joblib")
base = prep["features"]
W = 10

def rmse(y, p): return np.sqrt(mean_squared_error(y, p))
def nasa_score(y, p):
    d = np.asarray(p) - np.asarray(y)
    return float(np.sum(np.where(d < 0, np.exp(-d / 13) - 1, np.exp(d / 10) - 1)))

def add_rolling(df):
    df = df.sort_values(["unit_id", "cycle"]).copy()
    g = df.groupby("unit_id")[base]
    m = g.rolling(W, min_periods=1).mean().reset_index(level=0, drop=True)
    s = g.rolling(W, min_periods=2).std().reset_index(level=0, drop=True).fillna(0)
    m.columns = [f"{c}_m" for c in base]
    s.columns = [f"{c}_s" for c in base]
    return pd.concat([df, m, s], axis=1)

tr = add_rolling(pd.read_parquet("data/processed/train.parquet"))
val = add_rolling(pd.read_parquet("data/processed/val.parquet"))
test = add_rolling(pd.read_parquet("data/processed/test.parquet"))
feats = base + [f"{c}_m" for c in base] + [f"{c}_s" for c in base]

rf = RandomForestRegressor(n_estimators=200, min_samples_leaf=5, n_jobs=-1, random_state=42)
rf.fit(tr[feats], tr["RUL_clip"])

pv = rf.predict(val[feats])
print(f"VALIDATION  RMSE={rmse(val['RUL_clip'], pv):.2f}  MAE={mean_absolute_error(val['RUL_clip'], pv):.2f}")

last = test.groupby("unit_id").tail(1)
p = rf.predict(last[feats])
for nom, y in [("RUL plafonnée", last["RUL_clip"]), ("VRAIE RUL", last["RUL"])]:
    print(f"TEST vs {nom:14s} RMSE={rmse(y, p):.2f}  MAE={mean_absolute_error(y, p):.2f}  NASA={nasa_score(y, p):.0f}")

# Incertitude : l'écart-type des arbres prédit-il l'erreur ?
arbres = np.stack([t.predict(last[feats].to_numpy()) for t in rf.estimators_])
ecart = arbres.std(axis=0)
err = np.abs(p - last["RUL_clip"].to_numpy())
print("Écart-type moyen :", round(float(ecart.mean()), 2))
print("Corrélation écart-type / erreur absolue :", round(float(np.corrcoef(ecart, err)[0, 1]), 2))

joblib.dump({"model": rf, "features": feats, "window": W}, "data/processed/rul_rf_v2.joblib")