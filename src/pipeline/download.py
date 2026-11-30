from datasets import load_dataset
import os
os.makedirs("data/raw", exist_ok=True)
ds = load_dataset("SoyVitou/NASA-C-MAPSS-Turbofan-Engine", "FD001")

train = ds["train"].to_pandas()
test = ds["test"].to_pandas()

train.to_parquet("data/raw/fd001_train.parquet", index=False)
test.to_parquet("data/raw/fd001_test.parquet", index=False)

print(train.shape, test.shape)
print(train.columns.tolist())