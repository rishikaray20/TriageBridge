# LightGBM API used by the GBDT baseline (verified)

Verified 2026-12-03 against LightGBM **4.7.0** installed in `.venv` (`lightgbm/VERSION.txt`),
numpy 2.5.5, and the official parameter documentation. Used by
`src/triagebench/adapters/classifier/lightgbm_store.py` (ADR 0016).

## Why not scikit-learn

`lightgbm/compat.py` imports scikit-learn only inside `try` blocks, so `import lightgbm` works
without it. scikit-learn itself cannot be imported natively on the development machine:
Smart App Control blocks scipy's `_vode` DLL (see
[windows-smart-app-control.md](windows-smart-app-control.md), PLAN_PHASE2 step 0).
`lightgbm.basic` does import `scipy.sparse` at module level; that part of scipy loads fine.
We therefore use only the native API (`lightgbm.train`, `lightgbm.Dataset`,
`lightgbm.Booster`), never `LGBMClassifier`.

## Signatures (installed source)

| API | Source | What we rely on |
|---|---|---|
| `lightgbm.train(params, train_set, num_boost_round=100, ...) -> Booster` | `engine.py:108` | `params` take precedence over arguments |
| `Dataset(data, label=None, reference=None, weight=None, ..., feature_name="auto", categorical_feature="auto", params=None, free_raw_data=True, ...)` | `basic.py:1711` | numpy 2-D float32 input, per-row `weight`, `categorical_feature` as a list of names (needs `feature_name`) |
| `Booster(params=None, train_set=None, model_file=None, model_str=None)` | `basic.py:3691` | load from text with `model_str` |
| `Booster.model_to_string(num_iteration=None, start_iteration=0, importance_type="split") -> str` | `basic.py:4678` | text serialisation; appends `pandas_categorical:null` for numpy input |
| `Booster.save_model(filename, ...)` / `model_from_string(model_str)` | `basic.py:4568`, `4641` | equivalents for files; we write the string ourselves (atomic write, hashing) |
| `Booster.feature_importance(importance_type="split", iteration=None) -> np.ndarray` | `basic.py:5236` | `"gain"` returns float64 total gains; `"split"` int32 counts |
| `Booster.predict(data, ..., raw_score=False, ...)` | `basic.py:4821` | binary objective returns probabilities; return type is `np.ndarray | scipy.sparse.spmatrix | list[...]`, we check for `ndarray` |
| `Booster.feature_name() -> list[str]` | `basic.py:5192` | compared with the sidecar on load |
| `lightgbm.basic.LightGBMError(Exception)` | `basic.py:152` | translated to `ExternalServiceError` / `IntegrityError` |

## Parameters (official docs)

Source: <https://lightgbm.readthedocs.io/en/v4.6.0/Parameters.html> (newest versioned docs
fetched). With 4.7.0, every parameter below is echoed with the value we set in the
`parameters:` section that `model_to_string` writes (`[objective: binary]`,
`[deterministic: 1]`, `[force_row_wise: 1]`, `[seed: ...]`, `[num_threads: 2]`,
`[use_missing: 1]`, `[zero_as_missing: 0]`, ...), so 4.7 accepts them under these names.

- `objective="binary"`: binary log loss; "requires labels in {0, 1}".
- `deterministic=true`: "setting this to true should ensure the stable results when using
  the same data and the same parameters" (CPU only). We also set `force_row_wise=true`
  ("force row-wise histogram building"; it cannot be combined with `force_col_wise`) so the
  histogram strategy does not depend on LightGBM's automatic timing-based choice.
- `seed`: "used to generate other seeds, e.g. data_random_seed, feature_fraction_seed".
- `num_threads`: 0 = OpenMP default; fixed to 2 here (laptop with 7.7 GB RAM; results do not
  depend on it when `deterministic` is set, but we fix it anyway).
- `verbosity=-1`: fatal messages only.
- `num_leaves=31`, `learning_rate=0.1`, `min_data_in_leaf=20`, `max_cat_to_onehot=4`: the
  documented defaults, written explicitly so they are part of the recorded configuration.
- `categorical_feature`: values are cast to int32, must be non-negative ("all negative
  values will be treated as missing values"), and "floating point numbers in categorical
  features will be rounded towards 0". The docs say nothing about categories unseen in
  training.

Missing values (<https://lightgbm.readthedocs.io/en/v4.6.0/Advanced-Topics.html>): "LightGBM
uses NA (NaN) to represent missing values by default" (`use_missing=true`,
`zero_as_missing=false`). We encode a missing Wazuh level as NaN.

## Checked empirically (scratch script, 2026-12-03)

- Two trainings with the same data and parameters (`deterministic`, `force_row_wise`, `seed`,
  `num_threads`) produce byte-identical `model_to_string()` output; the unit test
  `test_training_is_deterministic` keeps checking this.
- Feature names with `:` are rejected: `LightGBMError: Do not support special JSON
  characters in feature name.` Hence rule-group columns are named `group_<name>` with every
  character outside `[A-Za-z0-9_]` replaced by `_`.
- For a categorical feature trained on codes 1-4, the codes 0, 99, -1 and NaN all received
  the same prediction as the other non-split categories, so an unseen category falls on the
  "not in the split's category set" side. We do not rely on this undocumented behaviour:
  rare values (fewer than `min_category_count` training alerts, default 10) and unseen
  values are both mapped to code 0 ("other"), so code 0 is a category the model was
  trained on whenever any value was rare.
- `Booster(model_str="garbage")` raises `LightGBMError` ("Model file doesn't specify the
  number of classes"), which the store maps to `IntegrityError`.
- Feasibility on santos (126,513 alerts, read-only, random targets, no labels read): streaming
  from OpenSearch about 1-2 min (dominant cost), related counts 0.3 s, matrix (24 columns)
  1.1 s, 200 boosting rounds 1.9 s, peak working set 86 MB. Extrapolated to the three
  training scenarios (1.17 M alerts): roughly 10-20 min of streaming and well under 1 GB.

## Linux runtime dependency (added by the lead, 2026-12-03)

`import lightgbm` in the `astral/uv:0.13.8-python3.12-trixie-slim` dev image failed with
`OSError: libgomp.so.1: cannot open shared object file` (observed). LightGBM's Linux wheel
links its shared library against the GNU OpenMP runtime. Debian trixie package `libgomp1`
(installed version 14.2.0-19, checked with `dpkg -s libgomp1` in the built image) provides
it. `docker/dev.Dockerfile` installs it for the dev/gates service, and CI installs it with
apt before the gates. The Windows wheel bundles its own OpenMP runtime and needs nothing.
