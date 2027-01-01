"""Candidate model knowledge attached to typed spectral propositions.

Models are forward empirical calibrations, not expert truth.  This module never
inverts a band position into composition and never changes B/H states.  Numeric
residuals require an explicitly protocol-matched observation.
"""
import json
import hashlib
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REGISTRY = ROOT / "config" / "spectral_model_knowledge.json"
REQUIRED = (
    "model_id", "mineral_family", "target_band_nm", "protocol", "equation",
    "role", "training", "domain", "validation", "evidence",
    "forbidden_inference", "scientific_status", "writeback_eligible",
    "executable",
)
WHITE = ("muscovite", "illite", "sericite", "phengite", "celadonite", "glauconite")
CHLORITE = ("chlorite", "clinochlore", "thuringite", "prochlorite")
TRIOCTAHEDRAL = ("biotite", "phlogopite", "annite")
MIXTURE_MARKERS = ("+", "mixture", "mixed", "others", "coating", "epidote", "calcite", "serpentine", "quartz")


def load_registry(path=DEFAULT_REGISTRY):
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if value.get("schema") != "spectral-model-knowledge/1.0":
        raise ValueError("unsupported model knowledge schema")
    models = value.get("models") or []
    ids = [model.get("model_id") for model in models]
    if not models or len(ids) != len(set(ids)):
        raise ValueError("model knowledge IDs must be nonempty and unique")
    for model in models:
        missing = [key for key in REQUIRED if key not in model]
        if missing:
            raise ValueError("%s: missing %s" % (model.get("model_id"), missing))
        if model["writeback_eligible"] is not False:
            raise ValueError("model knowledge cannot enable writeback")
        if model["scientific_status"] != "candidate_not_promoted":
            raise ValueError("model knowledge must remain a candidate")
        equation = model["equation"]
        variables = equation.get("variables") or []
        coefficients = equation.get("coefficients") or []
        if len(variables) != len(coefficients) or len(set(variables)) != len(variables):
            raise ValueError(model["model_id"] + ": invalid equation variables")
        numbers = coefficients + [equation.get("intercept")]
        if any(not isinstance(x, (int, float)) or not math.isfinite(x) for x in numbers):
            raise ValueError(model["model_id"] + ": nonfinite equation")
        if not model["evidence"] or not model["forbidden_inference"]:
            raise ValueError(model["model_id"] + ": evidence and forbidden inference required")
        for path_key, hash_key in (
            ("audit_report", "audit_summary_sha256"),
            ("input_manifest", "input_manifest_sha256"),
        ):
            expected = model["evidence"].get(hash_key)
            if expected is None:
                continue
            relative = model["evidence"].get(path_key)
            if not relative:
                raise ValueError(model["model_id"] + ": evidence hash lacks a source path")
            evidence_path = ROOT / relative
            if not evidence_path.is_file():
                raise ValueError(model["model_id"] + ": evidence source is unavailable: " + relative)
            actual = hashlib.sha256(evidence_path.read_bytes()).hexdigest()
            if actual != expected:
                raise ValueError(model["model_id"] + ": evidence hash mismatch: " + relative)
        if model["executable"]:
            ranges = model["domain"].get("ranges") or {}
            if any(variable not in ranges for variable in variables):
                raise ValueError(model["model_id"] + ": executable model lacks a variable range")
    return value


def sample_scope(entry, family):
    """Classify model scope without treating a sample label as proof of purity."""
    text = entry.lower()
    if family == "white_mica":
        if any(token in text for token in ("imt-1", "gds4")):
            return {"state": "out_of_scope_illite", "numeric_override_allowed": False}
        if any(token in text for token in TRIOCTAHEDRAL):
            return {"state": "out_of_scope_trioctahedral_mica", "numeric_override_allowed": False}
        if not any(token in text for token in WHITE):
            return {"state": "not_applicable", "numeric_override_allowed": False}
        if "illite" in text:
            return {"state": "illite_requires_separate_review", "numeric_override_allowed": True}
    elif family == "chlorite":
        if any(token in text for token in ("nmnh83369", "smr-14")):
            return {"state": "out_of_scope_known_blacklist", "numeric_override_allowed": False}
        if not any(token in text for token in CHLORITE):
            return {"state": "not_applicable", "numeric_override_allowed": False}
    else:
        return {"state": "not_applicable", "numeric_override_allowed": False}
    if any(marker in text for marker in MIXTURE_MARKERS):
        return {"state": "mixture_or_phase_scope_review_required", "numeric_override_allowed": True}
    return {"state": "candidate_scope_requires_independent_review", "numeric_override_allowed": True}


def applicable_models(sample, feature, packet, registry=None):
    registry = registry or load_registry()
    proposition = packet["source_proposition"]
    target = proposition.get("target") or {}
    wavelength = target.get("wavelength")
    if proposition.get("type") != "band_observation" or proposition.get("polarity") == "absent":
        return []
    if not isinstance(wavelength, (int, float)) or not math.isfinite(wavelength):
        return []
    out = []
    for model in registry["models"]:
        scope = sample_scope(sample["entry"], model["mineral_family"])
        if scope["state"] == "not_applicable":
            continue
        valid = model["protocol"]["valid_um"]
        if valid[0] <= wavelength <= valid[1]:
            out.append((model, scope))
    return out


def _protocol_match(observation, model):
    expected = model["protocol"]
    supplied = observation.get("protocol") or {}
    for key in ("name", "method", "continuum"):
        if supplied.get(key) != expected[key]:
            return False
    for key in ("window_um", "valid_um"):
        try:
            if len(supplied[key]) != 2 or any(
                abs(float(a) - float(b)) > 1e-12
                for a, b in zip(supplied[key], expected[key])
            ):
                return False
        except (KeyError, TypeError, ValueError):
            return False
    return True


def forward_evaluate(model, supplied, scope):
    """Evaluate composition→position with explicit evidence and domain gates."""
    base = {
        "model_id": model["model_id"], "role": model["role"],
        "scientific_status": "candidate_not_promoted",
        "composition_inversion_performed": False,
        "writeback_eligible": False,
    }
    if not model["executable"]:
        return dict(base, state="display_only_historical_comparator")
    if scope["state"].startswith("out_of_scope"):
        return dict(base, state=scope["state"])
    values = dict(supplied.get("values") or {})
    if not values or not supplied.get("composition_source") or not supplied.get("specimen_key"):
        return dict(base, state="evidence_missing_independent_composition")
    if supplied.get("composition_independent") is not True:
        return dict(base, state="evidence_missing_independence_declaration")
    if not supplied.get("scope_reviewed") or not supplied.get("scope_evidence"):
        return dict(base, state="evidence_missing_sample_scope_review")
    closure = model["domain"].get("closure")
    if closure:
        variables = closure["variables"]
        derive = closure.get("derive")
        if derive and derive not in values:
            others = [name for name in variables if name != derive]
            if all(name in values for name in others):
                values[derive] = closure["sum"] - sum(values[name] for name in others)
        if any(name not in values for name in variables):
            return dict(base, state="evidence_missing_closure_component")
        total = sum(values[name] for name in variables)
        if abs(total - closure["sum"]) > 1e-6 * max(1.0, abs(closure["sum"])):
            return dict(base, state="out_of_domain_closure_violation", closure_sum=total)
    for name, bounds in (model["domain"].get("ranges") or {}).items():
        if name not in values:
            return dict(base, state="evidence_missing_variable", variable=name)
        value = values[name]
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            return dict(base, state="evidence_missing_finite_variable", variable=name)
        if not bounds[0] <= value <= bounds[1]:
            return dict(base, state="out_of_domain_training_or_precision_range",
                        variable=name, value=value, allowed_range=bounds)
    equation = model["equation"]
    prediction = equation["intercept"] + sum(
        coefficient * values[name]
        for name, coefficient in zip(equation["variables"], equation["coefficients"])
    )
    result = dict(
        base, state="forward_prediction_for_review",
        predicted_position_nm=prediction, residual_nm=None,
        numerical_comparison_allowed=False,
        independent_composition_used=True,
    )
    if "observed_position_nm" not in supplied:
        return result
    observed = supplied.get("observed_position_nm")
    observation = {
        "position_nm": observed, "protocol": supplied.get("observation_protocol"),
    }
    if not supplied.get("observation_source"):
        result["state"] = "observation_source_missing"
        return result
    if not isinstance(observed, (int, float)) or not math.isfinite(observed):
        result["state"] = "observed_position_nonfinite"
        return result
    if not _protocol_match(observation, model):
        result["state"] = "protocol_matched_observation_missing"
        result["reason"] = "window/valid/raw-CR/method must all match; anchored half-depth output is not silently substituted"
        return result
    result.update(
        state="forward_prediction_and_protocol_matched_residual_for_review",
        residual_nm=observed - prediction,
        numerical_comparison_allowed=True,
        protocol_match=True,
    )
    return result


def attach_model_knowledge(sample, feature, packet, evaluation=None,
                           evaluation_method=None, measurement_metadata=None,
                           registry=None):
    """Attach candidate model cards without modifying the scientific evaluation."""
    registry = registry or load_registry()
    applicable = applicable_models(sample, feature, packet, registry)
    inputs = (measurement_metadata or {}).get("model_inputs") or {}
    models = []
    evaluations = []
    for model, scope in applicable:
        protocol_state = (
            "numerical_comparison_requires_explicit_protocol_matched_observation"
            if model["executable"] else "historical_display_only"
        )
        models.append({**model, "scope": scope, "observation_protocol_state": protocol_state})
        if model["model_id"] in inputs:
            evaluations.append(forward_evaluate(model, inputs[model["model_id"]], scope))
    if not applicable:
        state = "not_applicable"
    elif any(scope["state"].startswith("out_of_scope") for _, scope in applicable):
        state = "out_of_scope_or_review_required"
    elif any(scope["state"] != "candidate_scope_requires_independent_review" for _, scope in applicable):
        state = "scope_review_required"
    else:
        state = "candidate_models_available_for_review"
    return {
        "schema": "spectral-model-knowledge-attachment/1.0",
        "state": state,
        "applicable_models": models,
        "forward_evaluations": evaluations,
        "engine_evaluation_method": evaluation_method,
        "engine_band_position_used_for_model_residual": False,
        "default_protocol_relation": "not_assumed_equivalent",
        "numerical_comparison_allowed": any(
            row.get("numerical_comparison_allowed") for row in evaluations
        ),
        "composition_inversion_performed": False,
        "B_state_unchanged": True,
        "H_state_unchanged": True,
        "scientific_status": "candidate_not_promoted",
        "automatic_model_promotion": False,
        "writeback_eligible": False,
        "main_library_modified": False,
    }
