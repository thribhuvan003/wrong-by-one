"""Local web page: python -m feedcheck, then open http://127.0.0.1:8321"""
import argparse
import json
import sqlite3
import tempfile
from contextlib import closing
from functools import cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import repair, scenarios
from .importer import run_import
from .plain import plain_report
from .report import report
from .store import connect, get_run, to_json, transaction

ROOT = Path(__file__).resolve().parent
DAY = "2026-12-15"
MAX_BODY = 100_000


class Story:
    """One visitor's story: S1 is published, then the second file arrives as they left it."""

    def __init__(self, db, path):
        self.db, self.path = db, path

    def source(self):
        row = self.db.execute("SELECT pages, notice FROM carrier_file").fetchone()
        return scenarios.carrier(json.loads(row["pages"]), bool(row["notice"]))

    def send(self, pages, notice):
        if not (isinstance(pages, list) and len(pages) == 2 and all(isinstance(p, str) for p in pages) and isinstance(notice, bool)):
            raise ValueError("send two pages of text and whether the notice is included")
        with transaction(self.db):
            for table in ("carrier_file", "proposal", "novelty", "unresolved", "shipment", "raw_row", "raw_page", "listed", "run"):  # children first
                self.db.execute(f"DELETE FROM {table}")
            self.db.execute("INSERT INTO carrier_file VALUES (?,?)", (to_json(pages), notice))
        run_import(self.db, self.source(), "S1")
        run_import(self.db, self.source(), "S2")

    def state(self):
        row, presets = self.db.execute("SELECT pages, notice FROM carrier_file").fetchone(), scenarios.presets()
        file = {"pages": json.loads(row["pages"]), "notice": bool(row["notice"])}
        preset = next((p["id"] for p in presets if {k: p[k] for k in file} == file), None)
        runs = [get_run(self.db, r["id"]) for r in self.db.execute("SELECT id FROM run ORDER BY id DESC")]
        for run in runs:
            listed = self.db.execute("SELECT shipment_id, unusable FROM listed WHERE run_id = ?", (run["id"],)).fetchall()
            run["inventory"] = {"advertised_ids": [r["shipment_id"] for r in listed], "permitted_reject_ids": [r["shipment_id"] for r in listed if r["unusable"]]}
            run["rows"] = [dict(r) for r in self.db.execute("SELECT * FROM raw_row WHERE run_id = ? ORDER BY rowid", (run["id"],))]
        return {"file": file, "preset": preset, "presets": presets, "runs": runs, "day": DAY,
                "plain": self._plain(self.source()), "checked": report(self.path, self.source(), DAY),
                "truth": self._plain(scenarios.carrier(presets[0]["pages"], False)) if preset else None,
                "proposals": [repair.get_proposal(self.db, r["id"]) for r in self.db.execute("SELECT id FROM proposal ORDER BY id DESC")]}

    @staticmethod
    def _plain(source):
        try:
            return plain_report(source, "S2", "actual", DAY)
        except Exception as error:  # an ordinary script has no plan for bad input, so any crash is its result
            return {"error": f"{type(error).__name__}: {error}"}


@cache
def many(folder):
    """Both reports on a file of 400 parcels that loses none to eight of its late ones."""
    results = []
    for lost in range(9):
        with tempfile.TemporaryDirectory(dir=folder) as scratch:
            path, source = Path(scratch) / "many.db", scenarios.many(lost)[0]
            with closing(connect(path)) as db:
                run_import(db, source, "S1")
            checked, plain = report(path, scenarios.many(lost)[0], DAY), plain_report(scenarios.many(lost)[0], "S1", "actual", DAY)
        results.append({"plain": {k: plain[k] for k in ("numerator", "denominator")},
                        "checked": {k: v for k, v in checked.items() if k not in ("rows", "groups", "raw_refs", "eligible", "on_time")}})
    _, parcels, gone = scenarios.many(0)
    return {"parcels": [{"id": p["id"], "on_time": p["actual"] <= p["due"]} for p in parcels], "lost": gone,
            "truth": results[0]["plain"], "results": results}


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # Windows would let two copies share a port and answer in turn


def make_server(path, port):
    with closing(connect(path)) as db:
        if not db.execute("SELECT 1 FROM carrier_file").fetchone():
            lost = scenarios.presets()[1]
            Story(db, path).send(lost["pages"], lost["notice"])

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if not self._local():
                return
            if self.path == "/":
                self._send(200, (ROOT / "page.html").read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/state":
                with closing(connect(path)) as db:
                    self._send(200, Story(db, path).state())
            elif self.path == "/api/many":
                self._send(200, many(Path(path).parent))
            else:
                self._send(404, {"message": "Not found"})

        def do_POST(self):
            try:
                size = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(max(0, min(size, 10 * MAX_BODY)))  # read first: Windows drops the reply if data is left unread
                if not self._local():
                    return
                body = json.loads(raw) if 0 < size <= MAX_BODY else None
                if not isinstance(body, dict):
                    raise ValueError("send one JSON object, not too large")
                self._send(*self._act(body))
            except (KeyError, ValueError, TypeError, OverflowError, RecursionError) as error:
                self._send(400, {"message": f"The program could not use that request: {error}"})
            except repair.Refused as error:
                self._send(409, {"code": error.code, "message": str(error)})
            except sqlite3.Error as error:
                self._send(500, {"message": f"The database refused the change, so nothing was saved: {error}"})

        def _act(self, body):
            with closing(connect(path)) as db:
                story = Story(db, path)
                if self.path == "/api/report":
                    return 200, report(path, story.source(), body["day"], body.get("revision"))
                if self.path == "/api/send":
                    story.send(body["pages"], body["notice"])
                elif self.path == "/api/import":
                    run_import(db, story.source(), "S2")
                elif self.path == "/api/propose":
                    repair.propose(db, story.source(), int(body["run"]))
                elif self.path == "/api/decide":
                    repair.decide(db, story.source(), int(body["proposal"]), body["digest"], body["decision"], body["reviewer"])
                else:
                    return 404, {"message": "Not found"}
                return 200, story.state()

        def _local(self):
            """Refuse other websites: they cannot fake the Host, and their Origin and content type give them away."""
            host = f"127.0.0.1:{self.server.server_port}"
            allowed = self.headers.get("Host") == host and self.headers.get("Origin") in (None, f"http://{host}") \
                and (self.command == "GET" or self.headers.get("Content-Type") == "application/json")
            if not allowed:
                self._send(403, {"message": f"Open http://{host} directly."})
            return allowed

        def _send(self, status, content, kind="application/json"):
            data = content if isinstance(content, bytes) else json.dumps(content).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    return Server(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(prog="feedcheck")
    parser.add_argument("--db", type=Path, default=ROOT.parent / "var" / "story.db", help="use another file for a clean start")
    parser.add_argument("--port", type=int, default=8321)
    options = parser.parse_args()
    options.db.parent.mkdir(parents=True, exist_ok=True)
    try:
        server = make_server(options.db, options.port)
    except OSError:
        parser.exit(1, f"Port {options.port} is in use. Stop the other copy, or add --port {options.port + 1}\n")
    print(f"Open http://127.0.0.1:{server.server_port} (Ctrl+C stops it)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
