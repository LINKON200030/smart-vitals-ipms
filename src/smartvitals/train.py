# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Train and compare the models (R3, Output 1, Output 4).

    python -m smartvitals.train            # reads data/vitals.csv, writes models/ and docs/results/

Compares: most-frequent baseline, the NEWS2-style rule on raw readings, logistic regression,
random forest and gradient boosting, each with and without 15-minute trend features.
Everything is judged on patients the model has never seen.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import matplotlib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier

from . import features, rules

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SEED = 42
LABELS = rules.LABELS
CRIT = LABELS.index("Critical")


def make_model(name: str):
    if name == "Logistic regression":
        return make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler(),
                             LogisticRegression(max_iter=400, class_weight="balanced"))
    if name == "Random forest":
        return make_pipeline(SimpleImputer(strategy="median", add_indicator=True),
                             RandomForestClassifier(n_estimators=80, max_depth=14, min_samples_leaf=5,
                                                    class_weight="balanced_subsample", n_jobs=-1, random_state=SEED))
    return HistGradientBoostingClassifier(max_iter=150, learning_rate=0.1, class_weight="balanced", random_state=SEED)


def decide(proba: np.ndarray, threshold: float) -> np.ndarray:
    """Critical if P(Critical) >= threshold, otherwise the more likely of Normal and Warning."""
    out = np.where(proba[:, 1] >= proba[:, 0], 1, 0)
    out[proba[:, CRIT] >= threshold] = CRIT
    return out


def measure(y: np.ndarray, pred: np.ndarray) -> dict:
    normal = y == 0
    return {
        "critical_recall": round(float(recall_score(y == CRIT, pred == CRIT, zero_division=0)), 3),
        "critical_precision": round(float(precision_score(y == CRIT, pred == CRIT, zero_division=0)), 3),
        "macro_f1": round(float(f1_score(y, pred, average="macro", zero_division=0)), 3),
        "accuracy": round(float((y == pred).mean()), 3),
        "false_critical_per_100_normal": round(float(100 * (pred[normal] == CRIT).mean()), 2),
    }


def rule_predict(raw: pd.DataFrame) -> np.ndarray:
    """The points rule applied straight to each noisy reading (no machine learning)."""
    return np.array([LABELS.index(rules.classify(r, int(r["spo2_scale"]))) for r in raw.to_dict("records")])


def main(data_path: str = "data/vitals.csv") -> dict:
    t0 = time.time()
    data = pd.read_csv(ROOT / data_path)
    data = data[~data["dropped"]].reset_index(drop=True)
    X = features.build_dataset(data)
    y = data["status"].map({l: i for i, l in enumerate(LABELS)}).to_numpy()
    groups = data["patient_id"].to_numpy()

    train_idx, test_idx = next(GroupShuffleSplit(1, test_size=0.2, random_state=SEED).split(X, y, groups))
    assert not set(groups[train_idx]) & set(groups[test_idx]), "a patient is in both train and test"
    fit_idx = train_idx[::3]          # every 3rd training reading keeps training fast on a laptop
    print(f"{len(set(groups[train_idx]))} training patients, {len(set(groups[test_idx]))} unseen test patients")

    rows, fitted = [], {}
    majority = np.full(len(test_idx), np.bincount(y[train_idx]).argmax())
    rows.append({"model": "Most-frequent baseline", "features": "-", **measure(y[test_idx], majority)})
    rows.append({"model": "NEWS2-style rule (no ML)", "features": "raw reading",
                 **measure(y[test_idx], rule_predict(data.iloc[test_idx]))})
    for name in ["Logistic regression", "Random forest", "Gradient boosting"]:
        for label, cols in [("now", features.NOW), ("now + 15-min trends", features.TREND)]:
            m = make_model(name).fit(X.iloc[fit_idx][cols], y[fit_idx])
            start = time.perf_counter()
            pred = m.predict(X.iloc[test_idx][cols])
            ms = 1000 * (time.perf_counter() - start) / len(test_idx)
            rows.append({"model": name, "features": label, **measure(y[test_idx], pred), "ms_per_reading": round(ms, 4)})
            fitted[(name, label)] = m
            print(rows[-1])

    # ---- choose the Critical cut-off on training patients only (5-fold, grouped by patient) ----
    cols = features.TREND
    oof = np.zeros((len(fit_idx), 3))
    for tr, va in GroupKFold(5).split(fit_idx, y[fit_idx], groups[fit_idx]):
        m = make_model("Gradient boosting").fit(X.iloc[fit_idx[tr]][cols], y[fit_idx[tr]])
        oof[va] = m.predict_proba(X.iloc[fit_idx[va]][cols])
    grid = np.round(np.arange(0.05, 0.96, 0.01), 2)
    curve = []
    for t in grid:
        mm = measure(y[fit_idx], decide(oof, t))
        curve.append({"threshold": float(t), **mm})
    ok = [c for c in curve if c["critical_recall"] >= 0.92]      # aim above 0.90 to leave a margin
    threshold = max(ok, key=lambda c: c["threshold"])["threshold"] if ok else 0.5
    cv = next(c for c in curve if c["threshold"] == threshold)
    print("cut-off", threshold, "cross-validated:", cv)

    final = fitted[("Gradient boosting", "now + 15-min trends")]
    proba = final.predict_proba(X.iloc[test_idx][cols])
    pred = decide(proba, threshold)
    result = measure(y[test_idx], pred)
    rows.append({"model": "Gradient boosting, tuned cut-off (FINAL)", "features": "now + 15-min trends", **result})
    cm = confusion_matrix(y[test_idx], pred, labels=[0, 1, 2])
    test = data.iloc[test_idx]

    def subgroup(mask) -> dict:
        mask = np.asarray(mask)
        yy, pp = y[test_idx][mask], pred[mask]
        return {"readings": int(mask.sum()), "critical_readings": int((yy == CRIT).sum()),
                "critical_recall": round(float(recall_score(yy == CRIT, pp == CRIT, zero_division=0)), 3),
                "false_critical_per_100_normal": round(float(100 * (pp[yy == 0] == CRIT).mean()), 2)}

    fairness = {f"{g} risk": subgroup(test["risk_group"] == g) for g in ["Low", "Medium", "High"]}
    fairness["Diabetic"] = subgroup(test["diabetes"])
    fairness["Not diabetic"] = subgroup(~test["diabetes"])
    fairness["COPD (SpO2 scale 2)"] = subgroup(test["spo2_scale"] == 2)
    by_fault = {k: subgroup(test["fault"].fillna("").replace("", "none") == k)
                for k in ["none", "dropout", "artefact", "frozen", "impossible"]}
    days = len(test) / 1440
    false_alert_minutes_per_patient_day = round(float(((pred == CRIT) & (y[test_idx] != CRIT)).sum() / days), 1)

    # ---- tiny model for the phone (edge safety net) ----
    edge = make_pipeline(SimpleImputer(strategy="median"),
                         DecisionTreeClassifier(max_depth=5, min_samples_leaf=40, class_weight={0: 1, 1: 6},
                                                random_state=SEED))
    edge.fit(X.iloc[fit_idx][features.NOW], (y[fit_idx] == CRIT).astype(int))
    edge_pred = edge.predict(X.iloc[test_idx][features.NOW])
    edge_result = {"critical_recall": round(float(recall_score(y[test_idx] == CRIT, edge_pred)), 3),
                   "critical_precision": round(float(precision_score(y[test_idx] == CRIT, edge_pred)), 3)}

    # ---- save ----
    (ROOT / "models").mkdir(exist_ok=True)
    out = ROOT / "docs" / "results"
    out.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": final, "features": cols, "labels": LABELS, "threshold": threshold}, ROOT / "models" / "model.joblib", compress=3)
    joblib.dump({"model": edge, "features": features.NOW}, ROOT / "models" / "edge_tree.joblib", compress=3)
    size = lambda p: round((ROOT / "models" / p).stat().st_size / 1024, 1)  # noqa: E731
    card = {
        "name": "Smart Vitals status classifier", "version": datetime.now(timezone.utc).strftime("%Y.%m.%d"),
        "type": "HistGradientBoostingClassifier (scikit-learn)", "labels": LABELS, "features": cols,
        "critical_threshold": threshold,
        "data": {"source": "simulated (smartvitals.simulate, seed 7)", "patients": int(data["patient_id"].nunique()),
                 "readings": int(len(data)), "train_patients": int(len(set(groups[train_idx]))),
                 "test_patients": int(len(set(groups[test_idx]))),
                 "class_share_percent": {l: round(float(100 * (y == i).mean()), 2) for i, l in enumerate(LABELS)}},
        "cross_validation_at_threshold": cv, "test_unseen_patients": result,
        "false_critical_minutes_per_patient_day": false_alert_minutes_per_patient_day,
        "confusion_matrix_rows_true_cols_predicted": cm.tolist(), "fairness": fairness, "by_sensor_fault": by_fault,
        "edge_tree": {**edge_result, "size_kb": size("edge_tree.joblib")}, "model_size_kb": size("model.joblib"),
        "comparison": rows,
        "limits": "Trained and tested on simulated patients only. Labels come from a NEWS2-inspired rule on the "
                  "simulator's true values. Not validated on real patients; not a medical device.",
    }
    (ROOT / "models" / "model_card.json").write_text(json.dumps(card, indent=2))

    table = pd.DataFrame(rows).fillna("")
    md = ["# Model comparison (unseen test patients)", "",
          f"Generated by `python -m smartvitals.train` on {card['version']}. "
          f"{card['data']['train_patients']} training patients, {card['data']['test_patients']} test patients the models never saw.", "",
          "| Model | Features | Critical recall | Critical precision | Macro-F1 | Accuracy | False Critical per 100 Normal | ms per reading |",
          "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    md += [f"| {r['model']} | {r['features']} | {r['critical_recall']} | {r['critical_precision']} | {r['macro_f1']} | "
           f"{r['accuracy']} | {r['false_critical_per_100_normal']} | {r.get('ms_per_reading', '')} |" for r in table.to_dict("records")]
    md += ["", f"Critical cut-off chosen on training patients (5-fold, grouped by patient): **{threshold}**.", "",
           "## Final model: confusion matrix (rows = true, columns = predicted)", "",
           "| | Normal | Warning | Critical |", "| --- | --- | --- | --- |"]
    md += [f"| **{l}** | {cm[i][0]} | {cm[i][1]} | {cm[i][2]} |" for i, l in enumerate(LABELS)]
    md += ["", f"False Critical minutes per patient per day: **{false_alert_minutes_per_patient_day}** "
               "(before the one-alert-per-episode rule groups them).", "",
           "## Fairness: does it work equally well for each group?", "",
           "| Group | Readings | Critical readings | Critical recall | False Critical per 100 Normal |", "| --- | --- | --- | --- | --- |"]
    md += [f"| {k} | {v['readings']} | {v['critical_readings']} | {v['critical_recall']} | {v['false_critical_per_100_normal']} |"
           for k, v in fairness.items()]
    md += ["", "## By sensor fault (R9)", "",
           "| Reading had | Readings | Critical readings | Critical recall | False Critical per 100 Normal |", "| --- | --- | --- | --- | --- |"]
    md += [f"| {k} | {v['readings']} | {v['critical_readings']} | {v['critical_recall']} | {v['false_critical_per_100_normal']} |"
           for k, v in by_fault.items()]
    md += ["", "## Edge safety-net tree (runs on the phone)", "",
           f"Depth-5 decision tree on the current reading only: Critical recall {edge_result['critical_recall']}, "
           f"precision {edge_result['critical_precision']}, {card['edge_tree']['size_kb']} KB "
           f"(cloud model: {card['model_size_kb']} KB).", ""]
    (out / "model_comparison.md").write_text("\n".join(md))

    fig, ax = plt.subplots(1, 2, figsize=(11, 4.2))
    ax[0].plot([c["false_critical_per_100_normal"] for c in curve], [c["critical_recall"] for c in curve], color="#0B7A7A")
    ax[0].scatter([cv["false_critical_per_100_normal"]], [cv["critical_recall"]], color="#C2410C", zorder=3,
                  label=f"chosen cut-off {threshold}")
    ax[0].axhline(0.90, color="#888", ls="--", lw=1)
    ax[0].set(xlabel="False Critical alerts per 100 Normal readings", ylabel="Recall for Critical",
              title="Missed Criticals vs false alarms (cross-validation)")
    ax[0].legend()
    im = ax[1].imshow(cm / cm.sum(axis=1, keepdims=True), cmap="Blues", vmin=0, vmax=1)
    for i in range(3):
        for j in range(3):
            ax[1].text(j, i, f"{cm[i, j]:,}", ha="center", va="center", color="white" if cm[i, j] / cm[i].sum() > 0.5 else "black")
    ax[1].set(xticks=range(3), yticks=range(3), xticklabels=LABELS, yticklabels=LABELS, xlabel="Predicted", ylabel="True",
              title="Final model on unseen patients")
    fig.colorbar(im, ax=ax[1], fraction=0.046)
    fig.tight_layout()
    fig.savefig(out / "model_results.png", dpi=130)
    print(f"done in {time.time() - t0:.0f}s ->", result, "| edge:", edge_result)
    return card


if __name__ == "__main__":
    main()
