import numpy as np
import pandas as pd
from xgboost import XGBRegressor

from ...feature_engineering import BG_COLUMNS, TIME_COLUMNS, require
from .physical import fit_floor, floor_inputs


RESIDUAL_COLUMNS = TIME_COLUMNS + BG_COLUMNS + ["passive_capture_present", "bg_present"]
N_BLOCKS = 5

def build_residual_labels(df, target, quantile, n_blocks=N_BLOCKS):
    """Generate signed excess labels from floor predictions on later time blocks."""
    df = df.sort_values(["timestamp", "experiment_id"]).reset_index(drop=True)
    times = df["timestamp"].drop_duplicates().reset_index(drop=True)

    require(n_blocks >= 2 and len(times) >= n_blocks, "Too few timestamps for residual folds")
    require(df["experiment_id"].is_unique, "Duplicate experiment IDs in residual training data")

    blocks = np.array_split(np.arange(len(times)), n_blocks)
    labels = []
    coverage = []

    for fold, indices in enumerate(blocks):
        start = times.iloc[indices[0]]
        end = times.iloc[indices[-1]]
        block = df.loc[df["timestamp"].between(start, end)].copy()
        history = df.loc[df["timestamp"].lt(start)]

        report = {"fold": fold, "start": start, "end": end, "history_rows": len(history), "block_rows": len(block),
                  "labeled_rows": 0, "unseen_group_rows": 0, "initial_history": fold == 0}

        if fold > 0:
            known = set(floor_inputs(history)["target_protocol"])
            eligible = floor_inputs(block)["target_protocol"].isin(known)
            report["unseen_group_rows"] = int((~eligible).sum())
            block = block.loc[eligible].copy()

            if not block.empty:
                floor = fit_floor(history, target, quantile)
                block["floor_ms"] = floor.predict(floor_inputs(block))
                block["observed_excess_ms"] = block[target] - block["floor_ms"]
                block["fold"] = fold
                block["floor_fit_through"] = history["timestamp"].max()
                report["labeled_rows"] = len(block)
                labels.append(block)

        coverage.append(report)

    require(bool(labels), "No out-of-sample residual labels were generated")
    labels = pd.concat(labels, ignore_index=True)
    require(labels["floor_fit_through"].lt(labels["timestamp"]).all(),
            "A residual label used contemporaneous or future floor data")
    require(np.isfinite(labels["observed_excess_ms"]).all(), "Non-finite residual labels")

    return labels, pd.DataFrame(coverage)

def summarize_floor(rows):
    """Show where the floor sits across time, destinations and protocols."""
    rows = rows.copy()
    rows["below_floor"] = rows["observed_excess_ms"].lt(-1e-7)
    return rows.groupby(["fold", "dst_ip", "protocol"], as_index=False).agg(experiments=("experiment_id", "size"),
        start=("timestamp", "min"),
        end=("timestamp", "max"),
        median_floor_ms=("floor_ms", "median"),
        median_excess_ms=("observed_excess_ms", "median"),
        below_fraction=("below_floor", "mean")
    )

def select_residual_model(labels, valid, valid_excess, settings, seed):
    """Select tree count on the later week 2 validation partition."""
    params = dict(settings)
    keys = [key for key in ("early_stopping_round", "early_stopping_rounds") if key in params]
    require(len(keys) == 1, "Configure exactly one early stopping parameter")
    patience = int(params.pop(keys[0]))
    require(patience > 0, "Early stopping rounds must be positive")
    params["random_state"] = seed

    model = XGBRegressor(**params, early_stopping_rounds=patience)
    model.fit(
        labels[RESIDUAL_COLUMNS], labels["observed_excess_ms"],
        eval_set=[(valid[RESIDUAL_COLUMNS], valid_excess)],
        verbose=False
    )

    # best_iteration starts at zero. The final fit uses a fixed tree count.
    params["n_estimators"] = int(model.best_iteration) + 1
    return model, params
