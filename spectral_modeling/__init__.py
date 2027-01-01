"""Controlled, provenance-rich spectral calibration audit candidates."""

__version__ = "0.1.0"
SCIENTIFIC_STATUS = "candidate_not_promoted"
WRITEBACK_ELIGIBLE = False

from .validation import (bootstrap_ci, evaluate_model, fit_ols,
                         leave_groups_out_evaluation, loo_evaluation,
                         single_band_inverse_identifiability)

__all__ = [
    "bootstrap_ci", "evaluate_model", "fit_ols", "leave_groups_out_evaluation",
    "loo_evaluation", "single_band_inverse_identifiability",
    "SCIENTIFIC_STATUS", "WRITEBACK_ELIGIBLE",
]
