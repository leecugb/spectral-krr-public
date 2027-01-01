#!/usr/bin/env python3
"""Local/LAN card writeback service with optional collaborator sessions.

Trust boundary notes:
- Host/Origin/X-Spectral-Writeback headers defend browsers against cross-site
  request forgery; they are not a security boundary against non-browser clients.
- Without --collaborators (trusted-local loopback mode) any local process able to
  reach the port is trusted to submit review packages.
- ``manual_adjudication`` (manual_mark) arriving from a client is recorded as
  client-self-asserted (never server-verified human-click evidence); duplicate
  export detection hashes the canonical payload server-side.
"""
import argparse
import datetime
import hmac
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from transaction_workbench import TransactionWorkbench
from adjudication_common import export_payload_sha256
import alunite_reasoning as AR


WORKBENCH_SCRIPTS = ("core.js", "chart.js", "verdict.js")


def workbench_asset_version(name):
    asset = Path(__file__).resolve().parent / "workbench" / name
    return hashlib.sha256(asset.read_bytes()).hexdigest()[:16]


def alunite_asset_version():
    return workbench_asset_version("alunite.js")


def inject_workbench_asset_versions(content):
    """Version cached read-only scripts by content without changing source cards."""
    text = content.decode("utf-8")
    for name in WORKBENCH_SCRIPTS:
        version = workbench_asset_version(name)
        text = re.sub(rf"(/static/wb/{re.escape(name)}\?v=)[0-9a-f]+",
                      lambda match, value=version: match.group(1) + value, text)
    return text.encode("utf-8")

def inject_alunite_reasoning(content, card_name):
    """Inject a read-only candidate panel without changing the source card file."""
    if card_name not in AR.CARD_FILES.values():
        return content
    text = content.decode("utf-8")
    if "/static/wb/alunite.js" in text:
        return content
    tag = f'<script src="/static/wb/alunite.js?v={alunite_asset_version()}"></script>'
    index = text.rfind("</body>")
    if index < 0:
        raise ValueError(f"card body close missing: {card_name}")
    return (text[:index] + tag + "\n" + text[index:]).encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    root = None
    usgs = None
    status = None
    report_dir = None
    port = None
    public_origin = None
    public_host = None
    collaborators = {}
    sessions = {}
    session_lock = None
    login_attempts = {}
    transactions = None

    def log_message(self, fmt, *args):
        # Include client address so writebacks can be attributed to LAN machines.
        sys.stderr.write(f"card-writeback: {self.client_address[0]} " + (fmt % args) + "\n")

    def send_json(self, status, value, cookie=None):
        content = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if self.close_connection:
            self.send_header("Connection", "close")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(content)

    def valid_host(self):
        return self.headers.get("Host", "") == self.public_host

    def authorized_api(self):
        return (
            self.valid_host()
            and self.headers.get("Origin", "") == self.public_origin
            and self.headers.get("X-Spectral-Writeback") == "1"
        )

    def current_reviewer(self):
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        morsel = cookie.get("spectral_session")
        if not morsel:
            return None
        with self.session_lock:
            session = self.sessions.get(morsel.value)
            if not session or session["expires"] < time.time():
                return None
            return session["reviewer"]

    def require_write_session(self):
        if not self.collaborators:
            return True
        return self.current_reviewer() is not None

    def rebase_verdict(self, verdict):
        library = json.loads((self.root / "sample_parse_library.json").read_text(encoding="utf-8"))
        history = [item for item in library["version_control"]["history"] if item.get("source_sample") == verdict.get("sample")]
        previous_revision = max((item.get("source_export_revision", 0) for item in history), default=0)
        previous_change_id = history[-1].get("source_change_id") if history else None
        previous_export_change_id = previous_change_id if previous_revision > 0 else None
        vc = verdict["version_control"]
        last = vc["history"][-1]
        verdict["browser_revision"] = vc["revision"]
        last.update({
            "revision": previous_revision + 1,
            "previous_revision": previous_revision,
            "previous_change_id": previous_export_change_id,
            "change_id": "srv-" + uuid.uuid4().hex,
        })
        vc["revision"] = previous_revision + 1
        vc["previous_revision"] = previous_revision
        vc["previous_change_id"] = previous_export_change_id
        vc["history"] = ([{"change_id": previous_export_change_id, "revision": previous_revision, "previous_change_id": previous_change_id}] if previous_revision else []) + [last]
        verdict["revision_assigned_by"] = "writeback_service"

    def duplicate_export(self, digest):
        path = self.root / "expert_adjudications.json"
        if not path.exists():
            return False
        journal = json.loads(path.read_text(encoding="utf-8"))
        return any((event.get("source_export") or {}).get("sha256") == digest for event in journal.get("events", []))

    def do_GET(self):
        try:
            self._do_get()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as error:
            self.log_error("GET failed: %s", error)
            try:
                self.send_json(500, {"ok": False, "error": "internal server error"})
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _do_get(self):
        if not self.valid_host():
            self.send_error(403)
            return
        path = unquote(urlsplit(self.path).path)
        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path.startswith("/static/wb/"):
            asset = path.rsplit("/", 1)[-1]
            if asset not in {"core.js", "chart.js", "verdict.js", "alunite.js"}:
                self.send_error(403)
                return
            asset_path = Path(__file__).resolve().parent / "workbench" / asset
            if not asset_path.is_file():
                self.send_error(404)
                return
            content = asset_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "max-age=86400")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(content)
            return
        if path == "/api/alunite-reasoning":
            entry = parse_qs(urlsplit(self.path).query).get("entry", [""])[0]
            try:
                library = json.loads((self.root / "sample_parse_library.json").read_text(encoding="utf-8"))
                self.send_json(200, AR.evaluate_entry(library, entry))
            except ValueError as error:
                self.send_json(404, {"ok": False, "applicable": False, "error": str(error), "writeback_eligible": False})
            return
        if path == "/api/transactions":
            self.send_json(200, self.transactions.list())
            return
        if path == "/api/transactions/run":
            try:
                identifier = parse_qs(urlsplit(self.path).query).get("id", [""])[0]
                self.send_json(200, self.transactions.get(identifier))
            except Exception as error:
                self.send_json(400, {"ok": False, "error": str(error)})
            return
        if path == "/transactions":
            workbench_page = Path(__file__).resolve().parent / "transaction_workbench.html"
            if not workbench_page.is_file():
                self.send_error(404)
                return
            content = workbench_page.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline' data:; connect-src 'self'; img-src 'self' data:")
            self.end_headers()
            self.wfile.write(content)
            return
        if path == "/api/session":
            self.send_json(200, {"required": bool(self.collaborators), "reviewer": self.current_reviewer()})
            return
        if path == "/":
            path = "/index.html"
        card_dir = self.root / "sample_parse_cards_20261022/sample_parse_cards"
        target = (card_dir / path.lstrip("/")).resolve()
        if not target.is_relative_to(card_dir.resolve()) or target.suffix.lower() != ".html" or not target.is_file():
            self.send_error(404)
            return
        content = inject_workbench_asset_versions(target.read_bytes())
        content = inject_alunite_reasoning(content, target.name)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline' data:; connect-src 'self'; img-src 'self' data:")
        self.end_headers()
        self.wfile.write(content)

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= 25_000_000:
            raise ValueError("invalid request size")
        data = self.rfile.read(length)
        self._body_consumed = True
        return json.loads(data.decode("utf-8"))

    def drain_unread_body(self):
        """Consume any unread request body before closing an early-rejected POST.

        Prevents TCP RST (observed on Windows) from discarding the JSON error
        response when a client sent a body with a rejected request. Safe to call
        even after read_json() (it becomes a no-op once the body is consumed).
        """
        self.close_connection = True
        if getattr(self, "_body_consumed", False):
            return
        self._body_consumed = True
        try:
            remaining = min(int(self.headers.get("Content-Length", "0") or 0), 25_000_000)
        except ValueError:
            return
        while remaining > 0:
            chunk = self.rfile.read(min(remaining, 65536))
            if not chunk:
                break
            remaining -= len(chunk)

    def do_POST(self):
        path = urlsplit(self.path).path
        if not self.authorized_api():
            self.drain_unread_body()
            self.send_json(403, {"ok": False, "error": "same-origin writeback authorization failed"})
            return
        try:
            if path == "/api/session":
                self.login()
                return
            if path == "/api/session/logout":
                self.logout()
                return
            if path == "/api/transactions/dry-run":
                if not self.require_write_session():
                    self.drain_unread_body()
                    self.send_json(401, {"ok": False, "error": "login required", "code": "login_required"})
                    return
                payload = self.read_json()
                self.send_json(202, self.transactions.start(payload.get("id"), apply=False))
                return
            if path == "/api/transactions/apply":
                if not self.require_write_session():
                    self.drain_unread_body()
                    self.send_json(401, {"ok": False, "error": "login required", "code": "login_required"})
                    return
                payload = self.read_json()
                self.send_json(202, self.transactions.start(payload.get("id"), apply=True,
                                                             change_id=payload.get("change_id"),
                                                             confirmation=payload.get("confirmation")))
                return
            if path != "/api/writeback":
                self.drain_unread_body()
                self.send_json(404, {"ok": False, "error": "unknown endpoint"})
                return
            if not self.require_write_session():
                self.drain_unread_body()
                self.send_json(401, {"ok": False, "error": "login required", "code": "login_required"})
                return
            verdict = self.read_json()
            if verdict.get("schema_version") != 3 or verdict.get("verdict") != "corrected":
                raise ValueError("one-click endpoint accepts schema-3 corrected verdicts only")
            # Duplicate-export digest is always computed server-side over the canonical
            # payload; client-supplied original_export_sha256 is never trusted for dedup.
            original_digest = export_payload_sha256(verdict)
            if self.duplicate_export(original_digest):
                self.drain_unread_body()
                self.send_json(400, {"ok": False, "error": "duplicate exported verdict", "code": "duplicate_export"})
                return
            reviewer = self.current_reviewer()
            if self.collaborators and not reviewer:
                self.send_json(401, {"ok": False, "error": "login required", "code": "login_required"})
                return
            now = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
            review = verdict.setdefault("review", {})
            if not isinstance(review, dict):
                raise ValueError("review must be an object")
            review["reviewer"] = reviewer or ""
            review["reviewed_at"] = now
            self.rebase_verdict(verdict)
            verdict["original_export_sha256"] = original_digest
            case_id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex
            case_dir = self.report_dir / case_id
            case_dir.mkdir(parents=True, exist_ok=False)
            verdict_path = case_dir / "verdict.json"
            report_path = case_dir / "apply.json"
            verdict_path.write_text(json.dumps(verdict, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            importer = Path(__file__).resolve().parent / "import_verdict.py"
            command = [sys.executable, "-I", str(importer), "--root", str(self.root), "--verdict", str(verdict_path), "--usgs", str(self.usgs), "--status", str(self.status), "--applied-at", now, "--report", str(report_path), "--apply"]
            child_env = os.environ.copy()
            # HTTP writebacks never inherit an ambient grant-registry override; the
            # fixed registry next to import_verdict.py is used when present.
            child_env.pop("ADJUDICATION_GRANTS_PATH", None)
            child_env["SPECTRAL_WRITEBACK_EXPORT_SHA256"] = original_digest
            child_env["SPECTRAL_WRITEBACK_SESSION_AUTHENTICATED"] = "1" if reviewer else "0"
            completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, env=child_env)
            if completed.returncode:
                message = completed.stderr.strip().splitlines()[-1] if completed.stderr.strip() else "writeback failed"
                code = "stale_baseline" if "stale" in message or "out-of-order" in message or "already been applied" in message else "validation_failed"
                self.send_json(400, {"ok": False, "error": message, "code": code, "case": case_id})
                return
            report = json.loads(report_path.read_text(encoding="utf-8"))
            diff = report.get("diff") or {}
            self.send_json(200, {"ok": True, "sample": report["sample"], "verdict": report["verdict"], "reviewer": reviewer or "", "plan_id": report["plan_id"], "change_id": report["change_id"], "library_sha256": report["sha256_after"]["library"], "card_sha256": report["sha256_after"]["card"], "journal_sha256": report["sha256_after"].get("journal"), "human_adjudication_priority": diff.get("human_adjudication_priority", False), "human_adjudication_self_asserted": bool(diff.get("human_adjudication_self_asserted", False)), "human_adjudication_server_verified": bool(diff.get("human_adjudication_server_verified", False)), "human_adjudication_basis": diff.get("human_adjudication_basis"), "advisory_warnings": diff.get("advisory_warnings", []), "case": case_id})
        except Exception as error:
            self.send_json(400, {"ok": False, "error": str(error)})

    def login(self):
        if not self.collaborators:
            self.send_json(200, {"ok": True, "required": False, "reviewer": None})
            return
        address = self.client_address[0]
        now = time.time()
        with self.session_lock:
            attempts = [value for value in self.login_attempts.get(address, []) if now - value < 60]
            if len(attempts) >= 5:
                self.drain_unread_body()
                self.send_json(429, {"ok": False, "error": "too many login attempts; retry after 60 seconds"})
                return
        payload = self.read_json()
        token = payload.get("token", "")
        reviewer = next((user for user in self.collaborators.values() if hmac.compare_digest(user["token"], token)), None)
        with self.session_lock:
            attempts.append(now)
            self.login_attempts[address] = attempts
        if reviewer is None:
            self.send_json(403, {"ok": False, "error": "invalid access code"})
            return
        session_id = secrets.token_urlsafe(32)
        with self.session_lock:
            self.sessions[session_id] = {"reviewer": reviewer["display_name"], "expires": now + 28_800}
            self.login_attempts[address] = []
        cookie = f"spectral_session={session_id}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800"
        self.send_json(200, {"ok": True, "required": True, "reviewer": reviewer["display_name"]}, cookie=cookie)

    def logout(self):
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        morsel = cookie.get("spectral_session")
        if morsel:
            with self.session_lock:
                self.sessions.pop(morsel.value, None)
        self.send_json(200, {"ok": True}, cookie="spectral_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0")


def load_collaborators(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != 1 or not isinstance(data.get("users"), list) or not data["users"]:
        raise ValueError("collaborators.json must contain a non-empty users list")
    users = {}
    for user in data["users"]:
        if not isinstance(user.get("id"), str) or not isinstance(user.get("display_name"), str) or not user["display_name"].strip() or not isinstance(user.get("token"), str) or len(user["token"]) < 16 or user["token"].startswith(("change-me", "replace-")):
            raise ValueError("each collaborator needs id, display_name and a non-placeholder token of at least 16 characters")
        if user["id"] in users or user["display_name"] in {item["display_name"] for item in users.values()}:
            raise ValueError("collaborator IDs and display names must be unique")
        users[user["id"]] = user
    if len({user["token"] for user in users.values()}) != len(users):
        raise ValueError("collaborator tokens must be unique")
    return users


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--usgs", type=Path, required=True)
    parser.add_argument("--status", type=Path, default=Path(__file__).resolve().parent / "semantic_reaudit_v2/status.json")
    parser.add_argument("--report-dir", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--public-origin")
    parser.add_argument("--collaborators", type=Path)
    parser.add_argument("--transactions", type=Path, default=Path(__file__).resolve().parent / "transaction_registry.json")
    parser.add_argument("--open-browser", action="store_true")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        raise ValueError("invalid port")
    loopback = args.host in {"127.0.0.1", "localhost", "::1"}
    if not loopback and not args.collaborators:
        raise ValueError("LAN deployment requires --collaborators")
    if not loopback and not args.public_origin:
        raise ValueError("LAN deployment requires --public-origin matching the collaborators' browser origin")
    public_origin = args.public_origin or f"http://127.0.0.1:{args.port}"
    parsed = urlsplit(public_origin)
    if parsed.scheme != "http" or not parsed.netloc or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValueError("public origin must be a plain http origin such as http://workbench.example:8765")
    if parsed.netloc.split(":")[-1] != str(args.port):
        raise ValueError("public origin port does not match server port")
    Handler.root = args.root.resolve()
    Handler.usgs = args.usgs.resolve()
    Handler.status = args.status.resolve()
    Handler.report_dir = args.report_dir.resolve()
    Handler.report_dir.mkdir(parents=True, exist_ok=True)
    Handler.port = args.port
    Handler.public_origin = public_origin.rstrip("/")
    Handler.public_host = parsed.netloc
    Handler.session_lock = threading.Lock()
    Handler.transactions = TransactionWorkbench(Handler.root, Handler.usgs, Handler.status, args.transactions.resolve(), base_url=Handler.public_origin)
    # Check the versions sent over HTTP. Archived cards can legitimately
    # contain an older shared token before the per-script rewrite.
    try:
        cards = Handler.root / "sample_parse_cards_20261022/sample_parse_cards"
        card = min(cards.glob("[0-9][0-9][0-9]_*.html"), default=None)
        if card is not None:
            rendered = inject_workbench_asset_versions(card.read_bytes()).decode("utf-8")
            for name in WORKBENCH_SCRIPTS:
                expected = f"/static/wb/{name}?v={workbench_asset_version(name)}"
                if expected not in rendered:
                    print(f"WARNING: expected {expected} in rendered {card.name}", file=sys.stderr, flush=True)
    except Exception as error:
        print(f"WARNING: workbench hash self-check failed: {error}", file=sys.stderr, flush=True)
    if args.collaborators:
        Handler.collaborators = load_collaborators(args.collaborators.resolve())
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    url = Handler.public_origin + "/index.html"
    print(f"Spectral card writeback service: {url}", flush=True)
    print(f"Registered transaction workbench: {Handler.public_origin}/transactions", flush=True)
    if args.open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
