import pandas as pd
from pathlib import Path
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import QuantileRegressor
from sklearn.metrics import mean_pinball_loss
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from ...feature_engineering import require
from ..data import load_week
from ..persistence import new_id, read_json

project_root = Path(__file__).resolve().parents[3]
config_dir = project_root / "configs" / "training"
training_dir = project_root / "artifacts" / "training"

def floor_inputs(df):
    """Each destination/protocol pairs gets its own intercept. Expressing size in kilobytes keeps the fitted slope in
    ms per 1000 bytes."""

    return pd.DataFrame({"target_protocol": df['dst_ip'] + '/' + df['protocol'], "size_kb": df['packet_size']/1000.0},
                        index=df.index)

def fit_floor(train, target, quantile):
    require(0 < quantile < 1, "Invalid floor quantile")

    design = ColumnTransformer([("group", OneHotEncoder(drop="first", handle_unknown="error"), ["target_protocol"]),
                                ("size", "passthrough", ["size_kb"])])

    model = Pipeline([("design", design), ("floor", QuantileRegressor(quantile=quantile, alpha=0, solver="highs"))])

    return model.fit(floor_inputs(train), train[target])

def validate_floor(location, week, baseline_run, target, quantile):
    df, path = load_week(location, week, target)

    # reuse the experiment IDs assigned during baseline training
    assignment = pd.read_csv(training_dir / baseline_run / "split_assignments.csv", dtype={"experiment_id": "string"})
    assignment = assignment.loc[assignment["location"].eq(location) & assignment["week"].eq(week), ["experiment_id", "split"]]

    require(set(df["experiment_id"]) == set(assignment["experiment_id"]), "Week differs from baseline run")

    df = df.merge(assignment, on="experiment_id", validate="one_to_one")
    require(set(df["split"]) == {"train", "validation"}, "Unexpected baseline split")

    train = df.loc[df["split"].eq("train")]
    valid = df.loc[df["split"].eq("validation")]
    require(train["timestamp"].max() < valid["timestamp"].min(), "Split overlaps in time")

    model = fit_floor(train, target, quantile)

    columns = ["experiment_id", "location", "week", "timestamp", "clock_regime", "dst_ip", "protocol", "packet_size", target]
    rows = valid[columns].copy()
    rows["floor_ms"] = model.predict(floor_inputs(valid))

    # preserve signed excess so we can see when the floor exceeds floor RTT
    rows["observed_excess_ms"] = rows[target] - rows["floor_ms"]

    # zero_frac is a measurement-quality diagnostic, used only after prediction
    quality = pd.read_csv(path, usecols=["experiment_id", "zero_frac"], dtype={"experiment_id":"string"})
    rows = rows.merge(quality, on="experiment_id", validate="one_to_one")

    tolerance = 1e-7
    rows["below_floor"] = rows["observed_excess_ms"] < -tolerance
    rows["at_floor"] = rows["observed_excess_ms"].abs() <= tolerance
    rows["negative_floor"] = rows["floor_ms"] < -tolerance
    rows["has_zero_probe"] = rows["zero_frac"] > 0

    loss = mean_pinball_loss(rows[target], rows["floor_ms"], alpha=quantile)
    print(f"{location}: validation pinball loss = {loss:.3f} ms")

    return rows

def summarize(rows, groups):
    return rows.groupby(groups, as_index=False).agg(experiments=("experiment_id", "size"), median_floor_ms=("floor_ms", "median"),
                                                    below_fraction=("below_floor", "mean"), tied_fraction=("at_floor", "mean"),
                                                    negative_floors=("negative_floor", "sum"),
                                                    experiments_with_zero_probes=("has_zero_probe", "sum"))

def run(experiment, setting, output_roots):
    target = experiment["target"]
    frames = []

    for loc, week in experiment["weeks"].items():
        rows = validate_floor(loc, week["development"], setting["baseline_runs"][loc], target, setting["quantile"])
        frames.append(rows)

    rows = pd.concat(frames, ignore_index=True)
    summary = summarize(rows, ["location", "protocol"])
    by_target = summarize(rows, ["location", "dst_ip", "protocol"])

    destination = output_roots / new_id()
    destination.mkdir(parents=True)

    rows.to_csv(destination / "validation_predictions.csv", index=False)
    summary.to_csv(destination / "validation_summary.csv", index=False)
    by_target.to_csv(destination / "by_target.csv", index=False)

    print(summary.round(3).to_string(index=False))
    print(f"Saved {destination}")


if __name__ == '__main__':
    run(read_json(config_dir / "experiment.json"), read_json(config_dir / "hybrid.json"),
        project_root / "results" / "floor_validation")
