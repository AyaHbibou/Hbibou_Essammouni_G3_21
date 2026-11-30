import numpy as np
import pandas as pd
import joblib
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_squared_error, mean_absolute_error

prep = joblib.load("data/processed/prep.joblib")
features = prep["features"]

tr = pd.read_parquet("data/processed/train.parquet")
val = pd.read_parquet("data/processed/val.parquet")
test = pd.read_parquet("data/processed/test.parquet")

def rmse(y, p):
    return np.sqrt(mean_squared_error(y, p))

def nasa_score(y_true, y_pred):
    """Score asymétrique de C-MAPSS : une prédiction trop optimiste coûte plus cher."""
    d = np.asarray(y_pred) - np.asarray(y_true)
    return float(np.sum(np.where(d < 0, np.exp(-d / 13) - 1, np.exp(d / 10) - 1)))

# --- Entraînement ---
X_tr, y_tr = tr[features].to_numpy(), tr["RUL_clip"].to_numpy()
rf = RandomForestRegressor(
    n_estimators=200, min_samples_leaf=5, n_jobs=-1, random_state=42
)
rf.fit(X_tr, y_tr)

# --- Validation (moteurs jamais vus pendant l'entraînement) ---
p_val = rf.predict(val[features].to_numpy())
print(f"VALIDATION  RMSE={rmse(val['RUL_clip'], p_val):.2f}  "
      f"MAE={mean_absolute_error(val['RUL_clip'], p_val):.2f}")

# --- Test : dernier cycle observé de chacun des 100 moteurs ---
last = test.sort_values(["unit_id", "cycle"]).groupby("unit_id").tail(1)
X_last = last[features].to_numpy()
y_true = last["RUL_clip"].to_numpy()
p_test = rf.predict(X_last)
print(f"TEST (dernier cycle)  RMSE={rmse(y_true, p_test):.2f}  "
      f"MAE={mean_absolute_error(y_true, p_test):.2f}  "
      f"NASA score={nasa_score(y_true, p_test):.0f}")

# --- Incertitude : dispersion des prédictions des 200 arbres ---
arbres = np.stack([t.predict(X_last) for t in rf.estimators_])
ecart = arbres.std(axis=0)
print("Écart-type moyen des arbres :", round(float(ecart.mean()), 2))

joblib.dump(rf, "data/processed/rul_rf.joblib")