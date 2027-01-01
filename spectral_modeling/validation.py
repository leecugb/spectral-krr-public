"""Deterministic, rank-aware validation for small spectral calibration models."""
import numpy as np


def _arrays(X, y):
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    if X.ndim != 2 or y.ndim != 1 or len(X) != len(y):
        raise ValueError("X must be n×p and y must be a matching vector")
    if not np.isfinite(X).all() or not np.isfinite(y).all():
        raise ValueError("model inputs must be finite")
    return X, y


def fit_ols(X, y):
    """Fail closed when a least-squares fit has no residual identifiability."""
    X, y = _arrays(X, y)
    n, p = X.shape
    rank = int(np.linalg.matrix_rank(X)) if n and p else 0
    base = {"n_samples": n, "n_parameters": p, "rank": rank}
    if n <= p or rank < p:
        return dict(base, state="not_identifiable", coefficients=None,
                    reason="insufficient_residual_degrees" if n <= p else "rank_deficient")
    coefficients = np.linalg.lstsq(X, y, rcond=None)[0]
    predictions = X @ coefficients
    residuals = y - predictions
    centered = y - y.mean()
    sst = float(centered @ centered)
    condition = float(np.linalg.cond(X))
    return dict(
        base, state="identified", coefficients=coefficients.tolist(),
        predictions=predictions.tolist(), residuals=residuals.tolist(),
        rmse=float(np.sqrt(np.mean(residuals ** 2))),
        r2=float(1.0 - (residuals @ residuals) / sst) if sst > 0 else None,
        condition_number=condition if np.isfinite(condition) else None,
    )


def loo_evaluation(X, y):
    """Leave-one-out with explicit non-identifiable training folds."""
    X, y = _arrays(X, y)
    folds = []
    for index in range(len(y)):
        mask = np.arange(len(y)) != index
        fit = fit_ols(X[mask], y[mask])
        row = {"left_out": index, "state": fit["state"]}
        if fit["state"] == "identified":
            beta = np.asarray(fit["coefficients"])
            row["residual"] = float(y[index] - X[index] @ beta)
        else:
            row["residual"] = None
            row["reason"] = fit["reason"]
        folds.append(row)
    available = [row["residual"] for row in folds if row["residual"] is not None]
    complete = len(available) == len(y)
    return {
        "state": "identified" if complete else "not_identifiable",
        "rmse": float(np.sqrt(np.mean(np.square(available)))) if complete else None,
        "complete_folds": len(available), "folds": folds,
    }


def leave_groups_out_evaluation(X, y, groups):
    """Leave one specimen/library group out; never split a group across the fold."""
    X, y = _arrays(X, y)
    groups = [str(value) for value in groups]
    if len(groups) != len(y):
        raise ValueError("groups must match y")
    folds = []
    for group in sorted(set(groups)):
        test = np.array([value == group for value in groups])
        fit = fit_ols(X[~test], y[~test])
        row = {"group": group, "test_count": int(test.sum()), "state": fit["state"]}
        if fit["state"] == "identified":
            beta = np.asarray(fit["coefficients"])
            row["residuals"] = (y[test] - X[test] @ beta).tolist()
        else:
            row["residuals"] = None
            row["reason"] = fit["reason"]
        folds.append(row)
    residuals = [value for row in folds for value in (row["residuals"] or [])]
    complete = all(row["state"] == "identified" for row in folds)
    return {
        "state": "identified" if complete else "not_identifiable",
        "rmse": float(np.sqrt(np.mean(np.square(residuals)))) if complete else None,
        "folds": folds,
    }


def bootstrap_ci(X, y, reps=5000, seed=42):
    """Pairs bootstrap with rank accounting; failed draws never become coefficients."""
    X, y = _arrays(X, y)
    base = fit_ols(X, y)
    if base["state"] != "identified":
        return {"state": "not_identifiable", "reason": base["reason"],
                "accepted": 0, "rejected_rank": 0, "lower": None,
                "upper": None, "median": None}
    rng = np.random.default_rng(seed)
    rows = []
    rejected = 0
    for _ in range(reps):
        indices = rng.integers(0, len(y), len(y))
        sample = X[indices]
        if len(y) <= X.shape[1] or np.linalg.matrix_rank(sample) < X.shape[1]:
            rejected += 1
            continue
        rows.append(np.linalg.lstsq(sample, y[indices], rcond=None)[0])
    if not rows:
        return {"state": "not_identifiable", "reason": "all_bootstrap_draws_rank_deficient",
                "accepted": 0, "rejected_rank": rejected, "lower": None,
                "upper": None, "median": None}
    values = np.asarray(rows)
    return {
        "state": "identified", "accepted": len(rows), "rejected_rank": rejected,
        "lower": np.percentile(values, 2.5, axis=0).tolist(),
        "upper": np.percentile(values, 97.5, axis=0).tolist(),
        "median": np.percentile(values, 50, axis=0).tolist(),
        "seed": seed, "requested_replicates": reps,
    }


def evaluate_model(X, y, groups=None, bootstrap_reps=5000, seed=42):
    """Full fit + LOO + optional leave-group-out + bootstrap evidence."""
    fit = fit_ols(X, y)
    result = {"fit": fit, "loo": loo_evaluation(X, y)}
    if groups is not None:
        result["leave_groups_out"] = leave_groups_out_evaluation(X, y, groups)
    result["bootstrap"] = bootstrap_ci(X, y, reps=bootstrap_reps, seed=seed)
    return result


def single_band_inverse_identifiability(component_count=3, observation_count=1):
    """One band plus closure cannot uniquely recover three closed-set fractions."""
    dof = component_count - observation_count - 1
    return {
        "state": "not_uniquely_identifiable" if dof > 0 else "candidate_identifiable",
        "component_count": component_count, "band_observation_count": observation_count,
        "closure_constraint_count": 1, "residual_degrees_of_freedom": dof,
        "required_independent_constraints": dof,
        "note": "Forward calibration is not an automatic full-composition inversion; independent priors or measurements are required.",
    }
