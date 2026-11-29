# Internet Latency Decomposition

![Python](https://img.shields.io/badge/Python-3.x-blue)
![Status](https://img.shields.io/badge/Status-Active%20Research-yellow)

A machine learning research project that decomposes aggregated Internet Round-Trip Time (RTT) measurements into their constituent physical and logical components using a domain-informed Two-Stage Hybrid Residual Architecture.

Instead of treating latency as a simple "speed test," this system maps the underlying components of network delay—propagation, transmission, processing, and queuing—to enable geographic network profiling, anomaly detection, and granular performance insights.

---

## 🔬 Mathematical Framework & Architecture

The project is governed by the classical network delay equation:

$$
D_{\text{total}} = D_{\text{prop}} + D_{\text{trans}} + D_{\text{proc}} + D_{\text{queue}}
$$

Standard machine learning models struggle to balance the rigid physical laws of serialization with the highly non-linear chaos of human-driven network traffic. To solve this, the framework uses a Two-Stage Hybrid Residual Architecture that decouples physics from congestion modeling.

```text
[ Raw active probe RTT data ]
             │
             ▼
┌──────────────────────────────────────────────┐
│ STAGE 1: The Physical Layer                  │
│ (Linear/Quantile Regression)                 │ ───► Isolates D_trans & Base D_prop
└──────────────────────┬───────────────────────┘
                       │
                       ▼ Calculate Residuals:
          Residual = RTT_actual - RTT_physical
                       │
                       ▼ Target variable is isolated D_queue
┌──────────────────────────────────────────────┐
│ STAGE 2: The Congestion Layer                │
│ (XGBoost Regressor)                          │ ───► Models bursty queuing behavior
└──────────────────────────────────────────────┘
```


### Stage 1: The Physical Layer (Linear / Quantile Regression)

**Objective:** Capture the deterministic, structural physics of the network path.

**Mechanics:** Regresses packet size against RTT to isolate the linear transmission delay:

$$
D_{\text{trans}} = \frac{\text{Packet Size}}{\text{Link Bandwidth}}
$$

**Output:** Extracts the true link capacity (from the slope $\beta_1$) and the zero-congestion baseline physical path delay (from the intercept $\beta_0 \approx D_{\text{prop}} + D_{\text{proc}}$).

### Stage 2: The Congestion Layer (XGBoost)

**Objective:** Capture the stochastic, non-linear patterns of network queuing delay ($D_{\text{queue}}$).

**Mechanics:** Learns exclusively from the mathematical residuals left behind by Stage 1:

$$
\text{Residual } (D_{\text{queue}}) = \text{RTT}_{\text{actual}} - \text{RTT}_{\text{physical\_predicted}}
$$

**Features:** Utilizes concurrent passive capture metrics (traffic volume, packet rates), precise time-of-day cyclostationary variables, target destination signatures, and network protocol flags.

---

## 🛠️ Stack & Technologies

- **Core Language:** Python 3.x (100%)
- **Network Manipulation Engine:** Scapy (low-level packet crafting, L2 injection via `srp1()`, asynchronous passive sniffing)
- **Data Engineering:** Pandas, NumPy
- **Statistical Modeling & Machine Learning:** Scikit-Learn, XGBoost
- **Visualizations & EDA:** Matplotlib, Seaborn

---

## 📂 Repository Structure

```text
internet-latency-decomposition/
├─ artifacts/  # Stores each training run’s fitted model, configuration
│  └─ training/
│     ├─ in_linear_regression_20261128T174802Z_79bfa8e1cb
│     ├─ in_xgboost_20261128T174803Z_eaa864c866 
│     ├─ sg_linear_regression_20261128T174800Z_3341ec7c7c  
│     └─ sg_xgboost_20261128T174802Z_ca0727a37d 
├─ configs/  # Model training configurations
│  └─ training/
│     ├─ experiment.json
│     ├─ hybrid.json
│     ├─ linear_regression.json
│     └─ xgboost.json
├── data/
│  ├── features/  # Feature engineered data that will used for model training
│  ├── raw/  # Time-partitioned CSV logs from active & passive loops
│  ├── processed/  # Extracted features, scaled matrices, and isolated residuals
│  └── registry/  # Keeps the record of which dataset has been preprocessed
├── logs/  # Logs of preprocessing, feature engineering, model training are maintained here
├─ LICENSE
├─ notebooks/  # Jupyter notebooks for cross-country EDA
├─ notes/  # In-depth architectural & protocol analysis notes  
├─ README.md  # System documentation
├─ requirements.txt  # Project dependency manifest
├─ results/
│  ├─ comparisons/  # Comparison of baseline models' result
│  └─ floor_validation/  # Validation prediction of stage 1 hybrid model
└─ src/
   ├─ collection/  # Data collection orchestration
   │  ├─ capture/
   │  │  └─ passive.py  # Async background packet sniffing thread
   │  ├─ experiment/
   │  │  └─ runner.py  # Active probing loop & structural synchronization
   │  ├─ persistence/
   │  │  └─ csv_writer.py  # Time-partitioned serialization logic
   │  └─ probe/  # Protocol-specific packet builders
   │     ├─ base.py
   │     ├─ icmp.py
   │     ├─ tcp.py
   │     └─ udp.py
   ├─ feature_engineering.py
   ├─ modeling/
   │  ├─ baselines/
   │  │  ├─ linear_regression.py
   │  │  └─ xg_boost.py
   │  ├─ compare.py
   │  ├─ data.py
   │  ├─ evaluation.py
   │  ├─ hybrid/
   │  │  ├─ physical.py
   │  │  └─ __init__.py
   │  ├─ persistence.py
   │  ├─ splits.py
   │  └─ train.py
   ├─ orchestrator.py  # Main execution driver (Target/Size/Protocol sweeps)
   ├─ preprocessing.py  # Rolling feature extractors & Stage 1/2 data split pipeline
   └─ __init__.py
 
```

---


---

## 🗺️ Research Roadmap & Execution Timeline

This project performs a comparative geographical network study between Singapore (dense, low-propagation, tier-1 architecture) and India (geographically distributed, high-variance routing paths).

### Phase 1: High-Fidelity Data Collection

Run multi-week sweeps across 5 major global anycast DNS resolvers (8.8.8.8, 1.1.1.1, 9.9.9.9, OpenDNS, CleanBrowsing).

Capture protocol diversity across varied payload boundaries (64 to 1400 bytes) with concurrent background traffic sniffs.

**Milestone:** Establish robust, time-synchronized raw datasets for both geographic locations.

### Phase 2: Feature Engineering & Baseline Extrapolation (Weeks 1–2)

Clean raw datasets and map BPF-filtered incoming packets back to their unique experiment IDs.

Implement cyclic feature mapping (sine/cosine transformations) for time-of-day features to ensure 11:59 PM and 12:01 AM preserve structural proximity.

Extract temporal rolling windows from passive captures (e.g., historical packet frequency) as structural context for Stage 2.

### Phase 3: Hybrid Architecture Training & Evaluation (Weeks 3–5, Current Status)

Implement Stage 1 Quantile Regression to fit the lower bounding envelope of the packet sweeps, isolating physical propagation limits without congestion interference.

Pipeline the computed physical prediction values out, construct the residual array ($D_{\text{queue}}$), and optimize the Stage 2 XGBoost Regressor hyper-parameters via specialized time-series cross-validation splits.

Validate the performance improvements of the Hybrid Cascade against isolated standard baselines (Pure Linear Regression and Pure XGBoost).

### Phase 4: Comparative Cross-Country Analysis & Paper Compilation (Weeks 6+)

Document structural anomalies (e.g., Anycast routing updates tracked by packet TTL changes vs. localized bufferbloat).

Compile findings into a comprehensive academic research paper outlining the efficiency of domain-informed hybrid machine learning configurations over standard black-box architectures.

---

## 📊 Current Status & Preliminary Results

> _Last updated: 29 November 2026._

- ✅ Data collection and preprocessing: completed for the current Singapore and India datasets
- ✅ Feature engineering: one experiment-level feature CSV generated per location and week
- ✅ Standalone linear regression and XGBoost: trained on week 2 and evaluated on week 3 at both locations
- ✅ Hybrid Stage 1: fitted and validated the 10th-percentile RTT floor on week 2 (pinball loss: 1.095 ms for Singapore and 1.128 ms for India)
- ⏳ Hybrid Stage 2: residual XGBoost training and held-out evaluation of the combined model are pending

XGBoost had the lower test MAE in Singapore (21.75 ms) and India (18.90 ms). Linear regression had the lower RMSE in Singapore (40.20 ms), while XGBoost had the lower RMSE in India (37.78 ms).


---

## 🚀 How to Run

### Installation & System Setup

Because Scapy relies on low-level raw socket interaction to craft packets and access network interfaces, execution requires root/administrator privileges.

```bash
# Clone the repository
git clone https://github.com/irukagae/internet-latency-decomposition.git
cd internet-latency-decomposition

# Install dependencies
pip install -r requirements.txt
```

### Running Data Collection

```bash
# Run the orchestrator (requires root/admin for raw socket access)
python src/orchestrator.py
```

This sweeps across the configured DNS targets, payload sizes, and protocols, writing time-partitioned CSV logs to `data/raw/`.

---

### Executing Preprocessing of Raw data

```bash
# Run the preprocessing pipeline
python src/preprocessing.py --active data/raw/active_probe_raw_2026_08_w2.csv --passive data/raw/passive_probe_raw_2026_08_w2.csv --location in --week 2026_08_w2
```

This would perform the preprocessing for the raw data collected in Week2 of August from India.

---

### Running Feature Engineering

After preprocessing, run the feature engineering pipeline from the project root:
```bash
# Run the feature engineering pipeline
python src/feature_engineering.py
```

The pipeline combines active probe statistics and passive background-traffic features using `experiment_id`, producing one row per
experiment. It adds cyclic local-time features and categorical encodings, excludes unreliable TCP probe measurements, and validates the
resulting feature tables.

---

### Running Baseline Training

After feature engineering, activate the project environment and run the following commands from the repository root:

```bash
python -m pip install xgboost
python -m src.modeling.train
```

This trains standalone linear regression and XGBoost models for Singapore and India. Each model estimates `rtt_mean`. Week 2 supplies the chronological training and validation splits, and week 3 supplies the held-out test experiments.

Each run saves its fitted model, metrics, predictions, and split assignments under `artifacts/training/<run_id>/`. The comparison for both models is written to `results/comparisons/<comparison_id>/model_comparison.csv`.

---

### Running Hybrid Training: Stage 1 (Delay Floor)

In `configs/training/hybrid.json`, set `baseline_runs.sg` and `baseline_runs.in` to the corresponding linear regression run directory names from `artifacts/training/`. Each name must point to a run containing `split_assignments.csv`.

```bash
python -m src.modeling.hybrid.physical
```

This fits a separate 10th-percentile linear regression for each location and validates it on the same week 2 experiments used for baseline validation. The command prints the validation pinball loss and writes `validation_predictions.csv`, `validation_summary.csv`, and `by_target.csv` under `results/floor_validation/<run_id>/`.

Stage 2 will train XGBoost on the observed excess above the estimated floor. Training and evaluation of the combined hybrid model are pending.