"""A start script must refuse a port that is already answering.

This is the failure that cost an hour: a uvicorn from before a pull held 8010, a second one failed to
bind, and the start script reported success because /api/health answered - from the old process. The
guard is a shell function, so it is exercised as one.
"""
import http.server
import json
import socket
import subprocess
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / "scripts" / "port_guard.sh"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def run_guard(port: int) -> subprocess.CompletedProcess:
    script = f'. "{GUARD}"\nport_guard {port} "the app"\n'
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)


class _Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"commit": "deadbee", "memory": {"backend": "hindsight"}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class PortGuardTest(unittest.TestCase):
    def test_a_free_port_passes(self):
        result = run_guard(free_port())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_port_that_already_answers_is_refused(self):
        port = free_port()
        server = http.server.HTTPServer(("127.0.0.1", port), _Health)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = run_guard(port)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("already in use", result.stderr)
        self.assertIn("CANNOT START", result.stderr)

    def test_the_guard_is_wired_into_both_start_scripts(self):
        for name in ("backend.sh", "scripts/demo_real.sh"):
            text = (ROOT / name).read_text()
            self.assertIn("port_guard.sh", text, name)
            self.assertIn("port_guard ", text, name)


if __name__ == "__main__":
    unittest.main()
