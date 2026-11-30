import pandas as pd
from sklearn.model_selection import GroupShuffleSplit
from sklearn.preprocessing import StandardScaler
import joblib
import os
os.makedirs("data/processed", exist_ok=True)

UNIT, CYCLE, TARGET = "unit_id", "cycle", "RUL"
META = [UNIT, CYCLE, TARGET, "dataset", "split"]

train = pd.read_parquet("data/raw/fd001_train.parquet")
test = pd.read_parquet("data/raw/fd001_test.parquet")

# 1. Colonnes de mesure : tout sauf les métadonnées
features = [c for c in train.columns if c not in META]

# 2. Retirer les colonnes constantes dans le train (aucune information)
constantes = [c for c in features if train[c].nunique() <= 1]
features = [c for c in features if c not in constantes]
print("Colonnes constantes retirées :", constantes)
print("Colonnes conservées :", features)

# 3. Plafonner la RUL à 125 (pratique courante sur C-MAPSS)
train["RUL_clip"] = train[TARGET].clip(upper=125)
test["RUL_clip"] = test[TARGET].clip(upper=125)

# 4. Validation : découpage PAR MOTEUR à l'intérieur du train
gss = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=42)
tr_idx, val_idx = next(gss.split(train, groups=train[UNIT]))
tr, val = train.iloc[tr_idx].copy(), train.iloc[val_idx].copy()

# 5. Normalisation : apprise sur tr uniquement
scaler = StandardScaler().fit(tr[features])
for df in (tr, val, test):
    df[features] = scaler.transform(df[features])

# 6. Sauvegarde
tr.to_parquet("data/processed/train.parquet", index=False)
val.to_parquet("data/processed/val.parquet", index=False)
test.to_parquet("data/processed/test.parquet", index=False)
joblib.dump({"scaler": scaler, "features": features}, "data/processed/prep.joblib")

print(tr.shape, val.shape, test.shape)