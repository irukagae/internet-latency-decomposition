import numpy as np
import pandas as pd

from ...feature_engineering import require, require_columns
from .physical import floor_inputs
from .residual import RESIDUAL_COLUMNS


class HybridRTTModel:
    def __init__(self, location, floor_model, residual_model):
        self.location = location
        self.floor_model = floor_model
        self.residual_model = residual_model
        self.residual_columns = list(RESIDUAL_COLUMNS)

    def predict_parts(self, df):
        required = ["location", "dst_ip", "protocol", "packet_size"] + self.residual_columns
        require_columns(df, required, "Hybrid inputs")
        require(df["location"].eq(self.location).all(),
                f"Expected experiment rows from {self.location}")

        floor = self.floor_model.predict(floor_inputs(df))
        excess = self.residual_model.predict(df[self.residual_columns])

        parts = pd.DataFrame({"floor_ms": floor,"predicted_excess_ms": excess,"hybrid_rtt_ms": floor + excess}, index=df.index)

        require(np.isfinite(parts.to_numpy()).all(), "Non-finite hybrid prediction")
        return parts

    def predict(self, df):
        return self.predict_parts(df)["hybrid_rtt_ms"].to_numpy()
