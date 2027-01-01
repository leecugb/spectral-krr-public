#!/usr/bin/env python3
"""Run a reviewed transaction through one explicit, hash-gated verification pipeline."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from atomic_writes import atomic_write_many

PYTHON = sys.executable
CARD_AUDIT = Path(__file__).resolve().parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Pipeline:
    def __init__(self, args):
        self.args = args
        self.root = args.root.resolve()
        self.work = args.work.resolve()
        self.work.mkdir(parents=True, exist_ok=True)
        self.log_dir = self.work / "logs"
        self.log_dir.mkdir(exist_ok=True)
        self.paths = {"library": self.root / "sample_parse_library.json", "band": self.root / "band_kb.json",
                      "semantic": self.root / "semantic_feature_table.json", "semantic_csv": self.root / "semantic_feature_table.csv",
                      "ledger": self.root / "parse_review_ledger.csv", "groups": self.root / "group_rules_v3.json",
                      "group_meta": self.root / "group_rules_v3_meta.json", "calibration": self.root / "modifier_calibration.json",
                      "index_readonly": self.root / "sample_parse_cards_20261022/sample_parse_cards/index.html",
                      "card": self.root / "sample_parse_cards_20261022/sample_parse_cards" / args.card,
                      "journal": self.root / "expert_adjudications.json"}
        self.reports = {name: self.work / (name + ".json") for name in
                        ("dry_run", "applied", "verification", "cross_file", "static_svg", "browser", "full_browser")}
        self.steps = []

    def record(self, name, status, started, detail=None):
        self.steps.append({"step": name, "status": status, "seconds": round(time.monotonic() - started, 3), "detail": detail})

    def command(self, name, command, started=None, env=None):
        started = started or time.monotonic()
        completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=self.args.timeout, env=env)
        (self.log_dir / (name + ".log")).write_text((completed.stdout or "") + (completed.stderr or ""), encoding="utf-8")
        if completed.returncode:
            self.record(name, "failed", started, {"returncode": completed.returncode, "log": str(self.log_dir / (name + ".log"))})
            raise RuntimeError(f"{name} failed; see {self.log_dir / (name + '.log')}")
        self.record(name, "passed", started)

    def transaction_command(self, report, apply=False):
        command = [PYTHON, "-I", str(CARD_AUDIT / self.args.transaction), "--root", str(self.root), "--usgs", str(self.args.usgs),
                   "--status", str(self.args.status), "--applied-at", self.args.applied_at, "--report", str(report)]
        if apply:
            command.append("--apply")
        return command

    def verifier_command(self):
        return [PYTHON, "-I", str(CARD_AUDIT / self.args.verifier), "--root", str(self.root), "--usgs", str(self.args.usgs),
                "--status", str(self.args.status), "--applied-report", str(self.reports["applied"]),
                "--dry-report", str(self.reports["dry_run"]), "--output", str(self.reports["verification"])]

    def preflight(self):
        started = time.monotonic()
        dry = json.loads(self.reports["dry_run"].read_text(encoding="utf-8"))
        if dry.get("mode") != "dry-run":
            raise ValueError("transaction did not produce a dry-run")
        current = {name: sha(path) for name, path in self.paths.items()}
        if current != dry["sha256_before"]:
            raise ValueError("stale production baseline; dry-run was not applied")
        self.record("preflight", "passed", started, {"change_id": dry["change_id"], "counts": dry.get("counts")})
        return dry

    def verify_existing(self):
        started = time.monotonic()
        applied = json.loads(self.reports["applied"].read_text(encoding="utf-8"))
        dry = json.loads(self.reports["dry_run"].read_text(encoding="utf-8"))
        if applied.get("mode") != "applied" or applied["change_id"] != dry["change_id"]:
            raise ValueError("applied/dry-run identity mismatch")
        if applied["sha256_after"] != dry["sha256_after"] or applied["content_sha256_after"] != dry["content_sha256_after"]:
            raise ValueError("dry-run/apply hashes differ")
        current = {name: sha(path) for name, path in self.paths.items()}
        if current != applied["sha256_after"]:
            raise ValueError("current production does not match the applied report; refusing to validate a stale head")
        self.record("applied_hashes", "passed", started, {"change_id": applied["change_id"], "counts": applied.get("counts")})

    def post_verification(self):
        started = time.monotonic()
        self.command("verification", self.verifier_command(), started)
        with ThreadPoolExecutor(max_workers=2) as pool:
            cross = pool.submit(self.command, "cross_file", [PYTHON, "-I", str(CARD_AUDIT / "audit_cross_file_consistency.py"),
                                                               "--root", str(self.root), "--output", str(self.reports["cross_file"])])
            svg = pool.submit(self.command, "static_svg", [PYTHON, "-I", str(CARD_AUDIT / "audit_svg_endpoint_coordinates.py"),
                                                            "--root", str(self.root), "--output", str(self.reports["static_svg"])])
            cross.result(); svg.result()
        if self.args.skip_browser:
            self.record("browser", "not_run", time.monotonic(), "skip_browser requested")
            return
        card_path = self.paths["card"]
        browser_env = dict(os.environ, SPECTRAL_CARD_BASE_URL=self.args.base_url)
        with ThreadPoolExecutor(max_workers=2) as pool:
            targeted = pool.submit(self.command, "browser", ["node", str(CARD_AUDIT / self.args.browser), str(card_path), str(self.reports["browser"])], env=browser_env)
            full_command = ["node", str(CARD_AUDIT / "audit_all_cards_browser.mjs"),
                            str(card_path.parent), str(self.paths["library"]), str(self.reports["full_browser"])]
            if self.args.base_url:
                full_command.append(self.args.base_url)
            full = pool.submit(self.command, "full_browser", full_command)
            targeted.result(); full.result()

    def run(self):
        if self.args.verify_only:
            self.verify_existing()
        else:
            if self.args.reuse_dry_run:
                started = time.monotonic()
                if not self.reports["dry_run"].is_file():
                    raise ValueError("--reuse-dry-run requires an existing dry-run report")
                if self.reports["applied"].exists():
                    raise ValueError("applied report already exists; refusing to apply this transaction again")
                self.record("dry_run", "passed", started, {"reused": True})
            else:
                started = time.monotonic()
                self.command("dry_run", self.transaction_command(self.reports["dry_run"]), started)
            self.preflight()
            if self.args.apply:
                started = time.monotonic()
                self.command("apply", self.transaction_command(self.reports["applied"], apply=True), started)
                self.verify_existing()
            else:
                self.record("apply", "not_run", time.monotonic(), "dry-run only; explicit --apply not supplied")
                self.write_result()
                return self.result()
        self.post_verification()
        self.write_result()
        return self.result()

    def result(self):
        return {"mode": "verify-only" if self.args.verify_only else "applied" if self.args.apply else "dry-run",
                "change_id": json.loads(self.reports["applied" if self.args.apply or self.args.verify_only else "dry_run"].read_text(encoding="utf-8"))["change_id"],
                "steps": self.steps, "all_steps_passed": all(step["status"] in {"passed", "not_run"} for step in self.steps),
                "browser_run": not self.args.skip_browser, "reports": {name: str(path) for name, path in self.reports.items()}}

    def write_result(self):
        atomic_write_many({self.work / "pipeline_result.json": json.dumps(self.result(), ensure_ascii=False, indent=2) + "\n"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--usgs", type=Path, required=True)
    parser.add_argument("--status", type=Path, default=CARD_AUDIT / "semantic_reaudit_v2/status.json")
    parser.add_argument("--transaction", required=True, help="transaction script in card_audit")
    parser.add_argument("--verifier", required=True, help="independent verifier in card_audit")
    parser.add_argument("--browser", required=True, help="targeted browser script in card_audit")
    parser.add_argument("--card", required=True, help="target card filename")
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--applied-at", default=datetime.now(timezone.utc).isoformat())
    parser.add_argument("--apply", action="store_true", help="explicitly authorize the reviewed apply step")
    parser.add_argument("--reuse-dry-run", action="store_true", help="reuse the existing dry-run report with the same --applied-at; only valid with --apply")
    parser.add_argument("--verify-only", action="store_true", help="validate an existing applied/dry report pair without a new transaction")
    parser.add_argument("--skip-browser", action="store_true")
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--base-url", default="http://127.0.0.1:8765", help="HTTP origin used by browser verification")
    args = parser.parse_args()
    if args.apply and args.verify_only:
        parser.error("--apply and --verify-only are mutually exclusive")
    if args.reuse_dry_run and not args.apply:
        parser.error("--reuse-dry-run requires --apply")
    for name in (args.transaction, args.verifier, args.browser):
        path = (CARD_AUDIT / name).resolve()
        if not path.is_relative_to(CARD_AUDIT) or not path.exists():
            parser.error(f"script not found in card_audit: {name}")
    result = Pipeline(args).run()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["all_steps_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
