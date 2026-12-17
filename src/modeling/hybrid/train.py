import argparse
import hashlib
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from xgboost import XGBRegressor

from ...feature_engineering import require
from ..data import load_week
from ..persistence import new_id, read_json, save_run, training_dir, write_json
from .model import HybridRTTModel
from .physical import fit_floor, floor_inputs
from .residual import (
    N_BLOCKS, RESIDUAL_COLUMNS, build_residual_labels,
    select_residual_model, summarize_floor
)


project_root = Path(__file__).resolve().parents[3]
config_dir = project_root / "configs" / "training"
results_dir = project_root / "results" / "hybrid"

# The baseline comparison already reviewed for this project.
baseline_comparison = (
    project_root / "results" / "comparisons" /
    "20261128T174803Z_4175a38ef7" / "model_comparison.csv"
)

def read_assignments(run_dir):
    rows = pd.read_csv(run_dir / "split_assignments.csv", dtype={"experiment_id": "string"})
    require(rows["experiment_id"].is_unique, f"Duplicate split assignments: {run_dir}")
    rows["timestamp"] = pd.to_datetime(rows["timestamp"], utc=True, errors="raise")
    return rows

def attach_split(df, assignments, location, week, allowed):
    selected = assignments.loc[
        assignments["location"].eq(location) & assignments["week"].eq(week),
        ["experiment_id", "timestamp", "split"]
    ]
    require(set(selected["split"]) == set(allowed), f"Unexpected split labels for {week}")
    require(set(df["experiment_id"]) == set(selected["experiment_id"]),
            f"Experiment IDs differ from the baseline for {week}")

    joined = df.merge(selected, on=["experiment_id", "timestamp"], validate="one_to_one")
    require(len(joined) == len(df), f"Experiment timestamps differ from the baseline for {week}")
    return joined.sort_values(["timestamp", "experiment_id"]).reset_index(drop=True)

def check_input_hash(run_dir, path):
    manifest = read_json(run_dir / "manifest.json")
    # Baseline manifests can contain Windows path separators.
    hashes = {key.replace("\\", "/"): value for key, value in manifest["input_sha256"].items()}
    key = path.relative_to(project_root).as_posix()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    require(hashes.get(key) == digest, f"Weekly feature file differs from baseline input: {path}")

def score(actual, predicted):
    return {
        "n": len(actual),
        "mae_ms": float(mean_absolute_error(actual, predicted)),
        "rmse_ms": float(np.sqrt(mean_squared_error(actual, predicted))),
        "r2": float(r2_score(actual, predicted)) if actual.nunique() > 1 else None,
        "negative_prediction": int(np.sum(np.asarray(predicted) < 0))
    }

def evaluate(model, df, target):
    parts = model.predict_parts(df)
    columns = ["experiment_id", "timestamp", "location", "week", "split", "clock_regime",
               "dst_ip", "protocol", "packet_size", target]
    rows = df[columns].join(parts)
    rows["observed_excess_ms"] = rows[target] - rows["floor_ms"]
    rows["prediction_ms"] = rows["hybrid_rtt_ms"]
    rows["error_ms"] = rows["hybrid_rtt_ms"] - rows[target]
    rows["absolute_error_ms"] = rows["error_ms"].abs()

    return rows, {
        "floor_only": score(rows[target], rows["floor_ms"]),
        "hybrid": score(rows[target], rows["hybrid_rtt_ms"])
    }

def save_labels(labels, coverage, destination, prefix):
    columns = ["experiment_id", "timestamp", "location", "week", "dst_ip", "protocol",
               "packet_size", "fold", "floor_fit_through", "rtt_mean",
               "floor_ms", "observed_excess_ms"]
    labels[columns].to_csv(destination / f"{prefix}_labels.csv", index=False)
    coverage.to_csv(destination / f"{prefix}_coverage.csv", index=False)
    summarize_floor(labels).to_csv(destination / f"{prefix}_by_target.csv", index=False)

def compare_baselines(location, target, test_rows, assignments, paths,
                      hybrid_run, hybrid_metrics):
    comparison = pd.read_csv(baseline_comparison)
    selected = comparison.loc[comparison["location"].eq(location)]
    require(len(selected) == 2 and set(selected["model"]) == {"linear_regression", "xgboost"},
            f"Expected both standalone baselines for {location}")

    output = []
    expected = assignments.sort_values("experiment_id").reset_index(drop=True)

    for row in selected.itertuples(index=False):
        run_dir = training_dir / row.run_id
        config = read_json(run_dir / "config.json")
        require(config["target"] == target and config["location"] == location
                and config["model"] == row.model, f"Baseline config mismatch: {run_dir}")
        for path in paths:
            check_input_hash(run_dir, path)

        saved = read_assignments(run_dir).sort_values("experiment_id").reset_index(drop=True)
        require(saved[expected.columns].equals(expected), f"Different splits: {run_dir}")

        # Score the actual saved predictions against the same observations as the hybrid.
        predictions = pd.read_csv(run_dir / "prediction.csv", dtype={"experiment_id": "string"})
        predictions = predictions.loc[predictions["split"].eq("test")]
        paired = test_rows[["experiment_id", target]].merge(
            predictions[["experiment_id", "prediction_ms"]],
            on="experiment_id", validate="one_to_one"
        )
        require(len(paired) == len(test_rows) == len(predictions), "Baseline test IDs differ")
        output.append({"location": location, "model": row.model, "run_id": row.run_id,
                       **score(paired[target], paired["prediction_ms"])})

    output.append({"location": location, "model": "hybrid", "run_id": hybrid_run.name,
                   **hybrid_metrics})
    return output

def train_location(location, experiment, hybrid, xgb_settings, destination, final):
    target = experiment["target"]
    require(target == "rtt_mean", "Expected experiment-average RTT target")
    weeks = experiment["weeks"][location]
    quantile = hybrid["quantile"]
    reference = training_dir / hybrid["baseline_runs"][location]
    assignments = read_assignments(reference)

    development, dev_path = load_week(location, weeks["development"], target)
    check_input_hash(reference, dev_path)
    development = attach_split(development, assignments, location, weeks["development"],
                               ["train", "validation"])
    train = development.loc[development["split"].eq("train")]
    valid = development.loc[development["split"].eq("validation")]
    require(train["timestamp"].max() < valid["timestamp"].min(), "Week 2 split overlaps in time")

    destination.mkdir(parents=True)
    labels, coverage = build_residual_labels(train, target, quantile)
    save_labels(labels, coverage, destination, "selection")

    # The validation floor only sees the earlier training partition.
    selection_floor = fit_floor(train, target, quantile)
    valid_excess = valid[target] - selection_floor.predict(floor_inputs(valid))
    residual, final_settings = select_residual_model(
        labels, valid, valid_excess, xgb_settings, experiment["seed"]
    )

    selection_model = HybridRTTModel(location, selection_floor, residual)
    valid_rows, valid_metrics = evaluate(selection_model, valid, target)
    valid_rows.to_csv(destination / "validation_predictions.csv", index=False)
    summarize_floor(valid_rows.assign(fold="validation")).to_csv(
        destination / "validation_by_target.csv", index=False
    )
    write_json(destination / "validation_metrics.json", valid_metrics)
    write_json(destination / "selected_xgboost.json", final_settings)

    print(f"\n{location}: {len(labels)} residual training labels, "
          f"{len(valid)} validation experiments, {final_settings['n_estimators']} trees")
    print(pd.DataFrame(valid_metrics).T[["mae_ms", "rmse_ms", "r2"]].round(3).to_string())

    if not final:
        return []

    # Settings are now fixed. Rebuild out-of-sample labels across all of week 2.
    final_labels, final_coverage = build_residual_labels(development, target, quantile)
    save_labels(final_labels, final_coverage, destination, "final")
    final_floor = fit_floor(development, target, quantile)
    final_residual = XGBRegressor(**final_settings)
    final_residual.fit(final_labels[RESIDUAL_COLUMNS], final_labels["observed_excess_ms"])
    final_model = HybridRTTModel(location, final_floor, final_residual)

    test, test_path = load_week(location, weeks["test"], target)
    check_input_hash(reference, test_path)
    test = attach_split(test, assignments, location, weeks["test"], ["test"])
    require(development["timestamp"].max() < test["timestamp"].min(), "Week 3 overlaps week 2")
    test_rows, test_metrics = evaluate(final_model, test, target)

    config = {
        "model": "hybrid", "location": location, "target": target, "weeks": weeks,
        "reference_run": reference.name, "quantile": quantile, "n_blocks": N_BLOCKS,
        "floor_inputs": ["dst_ip", "protocol", "packet_size"],
        "residual_features": list(RESIDUAL_COLUMNS),
        "features": ["dst_ip", "protocol", "packet_size"] + list(RESIDUAL_COLUMNS),
        "seed": experiment["seed"], "selection_settings": xgb_settings,
        "final_settings": final_settings, "xgboost_version": version("xgboost"),
        "final_residual_training_rows": len(final_labels)
    }
    metrics = {
        "validation": valid_metrics["hybrid"], "test": test_metrics["hybrid"],
        "validation_floor_only": valid_metrics["floor_only"],
        "test_floor_only": test_metrics["floor_only"]
    }
    run_dir = save_run(config, final_model, metrics,
                       pd.concat([valid_rows, test_rows], ignore_index=True),
                       assignments, [dev_path, test_path])
    print(f"Saved {run_dir}")
    return compare_baselines(location, target, test_rows, assignments, [dev_path, test_path],
                             run_dir, test_metrics["hybrid"])

def main():
    parser = argparse.ArgumentParser(description="Train the hybrid RTT model")
    parser.add_argument("--location", choices=["all", "in", "sg"], default="all")
    parser.add_argument("--final", action="store_true",
                        help="Refit on week 2 and score the complete hybrid on week 3")
    args = parser.parse_args()

    experiment = read_json(config_dir / "experiment.json")
    hybrid = read_json(config_dir / "hybrid.json")
    xgb_settings = read_json(config_dir / "xgboost.json")
    locations = list(experiment["weeks"]) if args.location == "all" else [args.location]
    destination = results_dir / new_id()

    comparison = []
    for location in locations:
        comparison.extend(train_location(location, experiment, hybrid, xgb_settings,
                                         destination / location, args.final))

    if comparison:
        table = pd.DataFrame(comparison)
        table.to_csv(destination / "model_comparison.csv", index=False)
        print(table.round(3).to_string(index=False))

    print(f"\nResults: {destination}")


if __name__ == "__main__":
    main()