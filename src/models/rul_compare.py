import numpy as np
import pandas as pd
import joblib
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_squared_error, mean_absolute_error

base = joblib.load("data/processed/prep.joblib")["features"]

def rmse(y, p): return np.sqrt(mean_squared_error(y, p))
def nasa(y, p):
    d = np.asarray(p) - np.asarray(y)
    return float(np.sum(np.where(d < 0, np.exp(-d / 13) - 1, np.exp(d / 10) - 1)))

def build(df, w_mean=None, w_std=None):
    df = df.sort_values(["unit_id", "cycle"]).copy()
    cols = list(base)
    g = df.groupby("unit_id")[base]
    if w_mean:
        m = g.rolling(w_mean, min_periods=1).mean().reset_index(level=0, drop=True)
        m.columns = [f"{c}_m" for c in base]
        df = pd.concat([df, m], axis=1); cols += list(m.columns)
    if w_std:
        s = g.rolling(w_std, min_periods=2).std().reset_index(level=0, drop=True).fillna(0)
        s.columns = [f"{c}_s" for c in base]
        df = pd.concat([df, s], axis=1); cols += list(s.columns)
    return df, cols

tr0 = pd.read_parquet("data/processed/train.parquet")
va0 = pd.read_parquet("data/processed/val.parquet")
te0 = pd.read_parquet("data/processed/test.parquet")

variantes = {
    "A  brut":                (None, None),
    "B  + moyenne 5":         (5, None),
    "C  + moyenne 10":        (10, None),
    "D  + moyenne 10 + std":  (10, 10),
}

print(f"{'variante':24s} {'nb var':>6s} {'VAL(last)':>10s} {'TEST vraie RUL':>15s} {'NASA':>6s}")
for nom, (wm, ws) in variantes.items():
    tr, cols = build(tr0, wm, ws)
    va, _ = build(va0, wm, ws)
    te, _ = build(te0, wm, ws)
    rf = RandomForestRegressor(n_estimators=200, min_samples_leaf=5, n_jobs=-1, random_state=42)
    rf.fit(tr[cols], tr["RUL_clip"])
    va_last = va.groupby("unit_id").tail(1)
    te_last = te.groupby("unit_id").tail(1)
    r_val = rmse(va_last["RUL_clip"], rf.predict(va_last[cols]))
    p = rf.predict(te_last[cols])
    print(f"{nom:24s} {len(cols):6d} {r_val:10.2f} {rmse(te_last['RUL'], p):15.2f} {nasa(te_last['RUL'], p):6.0f}")