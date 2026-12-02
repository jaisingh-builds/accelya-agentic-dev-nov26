#!/usr/bin/env python3
"""Train the refund-risk model (synthetic). Run once by the trainer; model.json is committed. Learners never train.

    python3 day8/model/train_model.py        -> day8/model/model.json   (needs scikit-learn, trainer laptop only)

What it learns: how likely a refund the RULES would approve is to be disputed later (chargeback, duplicate claim).
The labels are SYNTHETIC: drawn from a known formula, so the model is predictable in class. Never real data.
Features (all derived, no PII; see MODEL_CARD.md):
  amount_ratio       refund_amount / high_value_threshold for the currency   0 .. <1 (>= 1 is R-HIGHVALUE, never scored)
  log_hours          ln(1 + hours from cancellation to the departure day)     0 .. ~6.6
  family_business    1 if the fare family is BUSINESS
  family_saver       1 if the fare family is SAVER                            (FLEX is the baseline)
The artefact is plain JSON (coefficients), so the endpoint needs no pickle and no library version match.
"""
import json
import math
import random
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

OUT = Path(__file__).resolve().parent / "model.json"
VERSION = "refund-risk-v1"
FEATURES = ["amount_ratio", "log_hours", "family_business", "family_saver"]
TRUE = {"intercept": -1.0, "amount_ratio": 3.5, "log_hours": -0.9, "family_business": 0.6, "family_saver": -0.3}


def sample(rnd):
    fam = rnd.choice(["FLEX", "SAVER", "BUSINESS"])
    x = {"amount_ratio": rnd.random() * 0.99, "log_hours": math.log1p(rnd.random() * 720),
         "family_business": 1.0 if fam == "BUSINESS" else 0.0, "family_saver": 1.0 if fam == "SAVER" else 0.0}
    z = TRUE["intercept"] + sum(TRUE[k] * x[k] for k in FEATURES)
    y = 1 if rnd.random() < 1 / (1 + math.exp(-z)) else 0
    return [x[k] for k in FEATURES], y


def main():
    rnd = random.Random(8)
    rows = [sample(rnd) for _ in range(20000)]
    X, y = np.array([r[0] for r in rows]), np.array([r[1] for r in rows])
    train, test = slice(0, 16000), slice(16000, 20000)
    clf = LogisticRegression(C=10.0, max_iter=1000).fit(X[train], y[train])
    auc = roc_auc_score(y[test], clf.predict_proba(X[test])[:, 1])
    model = {"model_name": "refund-risk", "model_version": VERSION, "type": "logistic_regression",
             "features": FEATURES, "coef": [round(float(c), 6) for c in clf.coef_[0]],
             "intercept": round(float(clf.intercept_[0]), 6),
             "training": {"data": "synthetic, seed 8, 20000 rows (16000 train / 4000 test)", "test_auc": round(float(auc), 4),
                          "positive_rate": round(float(y.mean()), 4)}}
    OUT.write_text(json.dumps(model, indent=1) + "\n")
    print(f"{VERSION}: coef {model['coef']} intercept {model['intercept']}  test AUC {auc:.3f} -> {OUT}")


if __name__ == "__main__":
    main()
