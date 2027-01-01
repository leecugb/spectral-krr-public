#!/usr/bin/env python3
"""Registered, human-confirmed local transaction execution without shell classifiers."""
import datetime
import json
import os
import re
import signal
import subprocess
import sys
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

CARD_AUDIT = Path(__file__).resolve().parent
VISUAL_REVIEW = (CARD_AUDIT / "visual_review").resolve()
UTC = datetime.timezone.utc
PIPELINE_TIMEOUT_SECONDS = 5400  # Six 900-second worst-case steps, with parallel verification.


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class TransactionSpec:
    id: str
    title: str
    transaction: str
    verifier: str
    browser: str
    card: str
    work: str

    @classmethod
    def from_value(cls, value):
        identifier = value.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", identifier):
            raise ValueError("transaction id must contain only letters, digits, dot, underscore or dash")
        title = value.get("title") or identifier
        if not isinstance(title, str) or not title.strip():
            raise ValueError("transaction title must be non-empty")
        fields = {}
        for name, suffix in (("transaction", ".py"), ("verifier", ".py"), ("browser", ".mjs"), ("card", ".html")):
            item = value.get(name)
            if not isinstance(item, str) or Path(item).name != item or item.startswith(".") or not item.endswith(suffix):
                raise ValueError(f"registered {name} must be a local basename ending in {suffix}")
            fields[name] = item
        work = value.get("work")
        if not isinstance(work, str) or not work or Path(work).is_absolute() or ".." in Path(work).parts or Path(work).parts[0] != "visual_review":
            raise ValueError("transaction work must be a relative visual_review directory")
        if not (CARD_AUDIT / fields["transaction"]).is_file() or not (CARD_AUDIT / fields["verifier"]).is_file() or not (CARD_AUDIT / fields["browser"]).is_file():
            raise ValueError("registered transaction, verifier and browser scripts must already exist")
        return cls(identifier, title, fields["transaction"], fields["verifier"], fields["browser"], fields["card"], work)


class TransactionWorkbench:
    def __init__(self, root, usgs, status, registry_path, base_url=None):
        self.root = Path(root).resolve()
        self.usgs = Path(usgs).resolve()
        self.status = Path(status).resolve()
        self.registry_path = Path(registry_path).resolve()
        self.base_url = (base_url or "http://127.0.0.1:8765").rstrip("/")
        data = read_json(self.registry_path)
        if data.get("format") != 1 or not isinstance(data.get("transactions"), list):
            raise ValueError("transaction registry must be format=1 with a transactions list")
        self.specs = {}
        for value in data["transactions"]:
            spec = TransactionSpec.from_value(value)
            if spec.id in self.specs:
                raise ValueError(f"duplicate transaction id: {spec.id}")
            self.specs[spec.id] = spec
        self.jobs = {}
        self.lock = threading.Lock()
        self.pipeline_lock = threading.Lock()
        self.recover_interrupted_jobs()

    def recover_interrupted_jobs(self):
        """No child can survive a service restart; mark stale running jobs terminal."""
        now = datetime.datetime.now(UTC).isoformat()
        for spec in self.specs.values():
            base = self.base_dir(spec)
            if not base.is_dir():
                continue
            for run in base.glob("run-*"):
                for name in ("job.json", "apply_job.json"):
                    path = run / name
                    if not path.is_file():
                        continue
                    try:
                        job = read_json(path)
                    except (OSError, ValueError):
                        continue
                    if job.get("status") != "running":
                        continue
                    job.update({"status": "failed", "finished_at": now,
                                "error": "interrupted by service restart; inspect logs before retry"})
                    try:
                        write_json(path, job)
                    except OSError:
                        pass

    def spec(self, identifier):
        if identifier not in self.specs:
            raise ValueError("unregistered transaction id")
        return self.specs[identifier]

    def base_dir(self, spec):
        target = (CARD_AUDIT / spec.work).resolve()
        if not target.is_relative_to(VISUAL_REVIEW):
            raise ValueError("transaction work directory escapes visual_review")
        return target

    def latest_job(self, identifier, dry_only=False):
        spec = self.spec(identifier)
        base = self.base_dir(spec)
        candidates = []
        if base.is_dir():
            for run in base.glob("run-*"):
                names = ("job.json",) if dry_only else ("apply_job.json", "job.json")
                for name in names:
                    path = run / name
                    if path.is_file():
                        try:
                            job = read_json(path)
                        except (json.JSONDecodeError, UnicodeDecodeError):
                            continue
                        if job.get("id") == run.name:
                            candidates.append(job)
        return max(candidates, key=lambda job: job.get("started_at", ""), default=None)

    def list(self):
        result = []
        for identifier in sorted(self.specs):
            spec = self.specs[identifier]
            result.append({"id": spec.id, "title": spec.title, "card": spec.card, "latest": self.latest_job(identifier)})
        return result

    def get(self, run_id):
        for identifier in self.specs:
            job = self.latest_job(identifier)
            if job and job.get("id") == run_id:
                return job
        raise ValueError("unknown transaction run")

    def start(self, identifier, apply=False, change_id=None, confirmation=None):
        spec = self.spec(identifier)
        with self.lock:
            if any(job.get("spec_id") == identifier and job.get("status") == "running" for job in self.jobs.values()):
                raise ValueError("this transaction is already running")
            if apply:
                dry = self.latest_job(identifier, dry_only=True)
                if not dry or dry.get("status") != "passed":
                    raise ValueError("a passed dry-run is required before apply")
                dry_report = Path(dry["work"]) / "dry_run.json"
                if not dry_report.is_file():
                    raise ValueError("dry-run report is missing")
                expected = read_json(dry_report)["change_id"]
                if not change_id or change_id != expected:
                    raise ValueError("change_id does not match the reviewed dry-run")
                if confirmation != "APPLY " + expected:
                    raise ValueError("manual confirmation must be exactly APPLY <change_id>")
                if (Path(dry["work"]) / "applied.json").exists():
                    raise ValueError("applied report already exists; refusing to apply again")
                invocation_path = Path(dry["work"]) / "invocation.json"
                if not invocation_path.is_file():
                    raise ValueError("dry-run invocation metadata is missing")
                invocation = read_json(invocation_path)
                if invocation.get("spec_id") != identifier or not invocation.get("applied_at"):
                    raise ValueError("invalid dry-run invocation metadata")
                run_dir = Path(dry["work"]).resolve()
                if run_dir.parent != self.base_dir(spec) or run_dir.name != dry["id"]:
                    raise ValueError("dry-run work directory does not match the registered run")
                job = {"id": dry["id"], "spec_id": identifier, "title": spec.title, "mode": "apply", "status": "running",
                       "work": str(run_dir), "change_id": expected, "started_at": datetime.datetime.now(UTC).isoformat(),
                       "applied_at": invocation["applied_at"], "dry_run_sha256": dry.get("dry_run_sha256")}
                write_json(run_dir / "apply_job.json", job)
                self.jobs[job["id"]] = job
            else:
                base = self.base_dir(spec)
                stamp = datetime.datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
                run_dir = base / f"run-{stamp}-{uuid.uuid4().hex[:8]}"
                run_dir.mkdir(parents=True, exist_ok=False)
                applied_at = datetime.datetime.now(UTC).isoformat()
                job = {"id": run_dir.name, "spec_id": identifier, "title": spec.title, "mode": "dry-run", "status": "running",
                       "work": str(run_dir), "started_at": applied_at, "applied_at": applied_at}
                write_json(run_dir / "invocation.json", {"format": 1, "spec_id": identifier, "applied_at": applied_at})
                write_json(run_dir / "job.json", job)
                self.jobs[job["id"]] = job
        thread = threading.Thread(target=self.execute, args=(job["id"], apply), daemon=True)
        thread.start()
        return job

    def run_pipeline(self, command):
        """Run the pipeline with a Windows process-tree kill on timeout."""
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding="utf-8", errors="replace",
                                   creationflags=creationflags, start_new_session=os.name != "nt")
        try:
            stdout, stderr = process.communicate(timeout=PIPELINE_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            if process.poll() is None:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                   capture_output=True, timeout=30)
                else:
                    os.killpg(process.pid, signal.SIGKILL)
            if process.poll() is None:
                process.kill()
            stdout, stderr = process.communicate(timeout=10)
            raise TimeoutError(f"transaction pipeline exceeded {PIPELINE_TIMEOUT_SECONDS} seconds; process tree terminated")
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)

    def execute(self, run_id, apply):
        job = self.jobs[run_id]
        spec = self.specs[job["spec_id"]]
        work = Path(job["work"])
        command = [sys.executable, "-I", str(CARD_AUDIT / "transaction_pipeline.py"),
                   "--root", str(self.root), "--usgs", str(self.usgs), "--status", str(self.status),
                   "--transaction", spec.transaction, "--verifier", spec.verifier, "--browser", spec.browser,
                   "--card", spec.card, "--work", str(work), "--applied-at", job["applied_at"],
                   "--timeout", "900", "--base-url", self.base_url]
        if apply:
            command.extend(["--apply", "--reuse-dry-run"])
        status, error, result = "failed", None, None
        try:
            with self.pipeline_lock:
                completed = self.run_pipeline(command)
            (work / "service.log").write_text((completed.stdout or "") + (completed.stderr or ""), encoding="utf-8")
            status = "passed" if completed.returncode == 0 else "failed"
            error = None if completed.returncode == 0 else "transaction pipeline failed; inspect service.log and pipeline logs"
            result_path = work / "pipeline_result.json"
            if result_path.is_file():
                try:
                    result = read_json(result_path)
                except (OSError, ValueError) as read_error:
                    status, error = "failed", f"pipeline result is unreadable: {read_error}"
            elif status == "passed":
                status, error = "failed", "pipeline exited successfully without a result report"
        except Exception as exc:
            status, error = "failed", str(exc)
        finally:
            job.update({"status": status, "finished_at": datetime.datetime.now(UTC).isoformat(), "error": error,
                        "all_steps_passed": bool(result and result.get("all_steps_passed")), "result": result})
            if result and result.get("change_id"):
                job["change_id"] = result["change_id"]
            if status == "passed":
                dry_report = work / "dry_run.json"
                if dry_report.is_file():
                    import hashlib
                    job["dry_run_sha256"] = hashlib.sha256(dry_report.read_bytes()).hexdigest()
            try:
                write_json(work / ("apply_job.json" if apply else "job.json"), job)
            except OSError as write_error:
                job["status"] = "failed"
                job["error"] = f"failed to persist terminal job state: {write_error}"
            with self.lock:
                self.jobs[run_id] = job
