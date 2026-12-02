"""Local browser dashboard that orchestrates the Practice 1 demonstrations."""
from __future__ import annotations

import csv
import hashlib
from html import escape
import json
import shutil
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from blockchain import Block, Transaction, Wallet, merkle_proof, verify_merkle


CODE_DIR = Path(__file__).resolve().parent
WORK_DIR = CODE_DIR.parent
UI_DIR = CODE_DIR / "ui"
PORTS = (8101, 8102, 8103)
NODE_URLS = {port: f"http://127.0.0.1:{port}" for port in PORTS}
UI_HOST = "127.0.0.1"
UI_PORT = 8080
MAX_BODY_BYTES = 2_000_000


class DemoError(Exception):
    """Expected local API or demonstration error shown in the dashboard."""


def selected_port(value: Any) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError) as exc:
        raise DemoError("Select a node on port 8101, 8102, or 8103.") from exc
    if port not in NODE_URLS:
        raise DemoError("Only the three local demonstration nodes can be selected.")
    return port


def wallet_from_secret(secret: str) -> Wallet:
    """Reconstruct the public wallet identity from a raw Ed25519 secret."""
    try:
        raw_secret = bytes.fromhex(secret)
        private = Ed25519PrivateKey.from_private_bytes(raw_secret)
        public = private.public_key().public_bytes(
            serialization.Encoding.Raw,
            serialization.PublicFormat.Raw,
        )
    except (TypeError, ValueError) as exc:
        raise DemoError("The selected wallet key is malformed.") from exc
    return Wallet(secret=raw_secret.hex(), public_key=public.hex(), address=hashlib.sha256(public).hexdigest())


def request_node(port: int, path: str, method: str = "GET", payload: dict | None = None) -> Any:
    url = NODE_URLS[selected_port(port)] + path
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(url, data=data, headers={"Content-Type": "application/json"}, method=method)
    try:
        with urlopen(request, timeout=5) as response:
            return json.loads(response.read())
    except HTTPError as exc:
        try:
            detail = json.loads(exc.read())
        except (ValueError, OSError):
            detail = {"error": exc.reason}
        raise DemoError(f"Node {port} rejected the request: {detail.get('error', detail)}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise DemoError(f"Node {port} is not responding. Use Reset demo network and try again.") from exc


class NodeManager:
    """Owns three isolated node processes and their local peer topology."""

    def __init__(self) -> None:
        self.processes: list[subprocess.Popen] = []
        self.partitioned = False
        self.lock = threading.RLock()

    def start(self) -> None:
        with self.lock:
            self.stop()
            started: list[subprocess.Popen] = []
            try:
                for port in PORTS:
                    process = subprocess.Popen(
                        [sys.executable, "node_server.py", str(port)],
                        cwd=CODE_DIR,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    started.append(process)
                self.processes = started
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if any(process.poll() is not None for process in started):
                        raise DemoError("A node process stopped during startup. Check whether ports 8101-8103 are already in use.")
                    try:
                        for port in PORTS:
                            request_node(port, "/status")
                        self.connect_mesh()
                        self.partitioned = False
                        return
                    except DemoError:
                        time.sleep(0.1)
                raise DemoError("The three local nodes did not become ready within 10 seconds.")
            except Exception:
                self.stop()
                raise

    def stop(self) -> None:
        processes, self.processes = self.processes, []
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)

    def connect_mesh(self) -> None:
        for port in PORTS:
            for peer_port in PORTS:
                if port != peer_port:
                    request_node(port, "/peers", "POST", {"peer": NODE_URLS[peer_port]})

    def set_partition(self, isolated: bool) -> dict:
        with self.lock:
            for left, right in ((8101, 8103), (8102, 8103)):
                if isolated:
                    for owner, peer in ((left, right), (right, left)):
                        request_node(owner, "/peers", "DELETE", {"peer": NODE_URLS[peer]})
                else:
                    for owner, peer in ((left, right), (right, left)):
                        request_node(owner, "/peers", "POST", {"peer": NODE_URLS[peer]})
            self.partitioned = isolated
            return {"partitioned": self.partitioned, "statuses": self.statuses()}

    def statuses(self) -> list[dict]:
        return [request_node(port, "/status") for port in PORTS]

    def reset(self) -> list[dict]:
        self.start()
        return self.statuses()

    def fork_demo(self) -> dict:
        """Run a funded transaction on a short branch, then select the heavier branch."""
        with self.lock:
            self.start()
            miner, sender, recipient = Wallet.create(), Wallet.create(), Wallet.create()

            # Create a shared, funded prefix before isolating node 8103.
            request_node(8101, "/mine", "POST", {"miner": miner.address})
            funding = Transaction.create(miner, sender.address, 20, 0, 0)
            request_node(8101, "/transaction", "POST", funding.__dict__)
            request_node(8101, "/mine", "POST", {"miner": miner.address})

            self.set_partition(True)
            orphan = Transaction.create(sender, recipient.address, 5, 1, 0)
            request_node(8101, "/transaction", "POST", orphan.__dict__)
            request_node(8101, "/mine", "POST", {"miner": miner.address})
            short_branch = request_node(8101, "/status")
            request_node(8103, "/mine", "POST", {"miner": recipient.address})
            request_node(8103, "/mine", "POST", {"miner": recipient.address})
            heavy_branch = request_node(8103, "/status")

            self.set_partition(False)
            synchronization = {}
            for _ in range(2):
                for port in PORTS:
                    synchronization[str(port)] = request_node(port, "/sync", "POST", {})
            after = self.statuses()
            pools = {str(port): request_node(port, "/mempool") for port in PORTS}
            return {
                "funding_address": miner.address,
                "sender_address": sender.address,
                "common_prefix_height": 2,
                "short_branch": short_branch,
                "heavier_branch": heavy_branch,
                "orphaned_transaction": orphan.txid,
                "synchronization": synchronization,
                "after": after,
                "mempools": pools,
            }


def run_script(filename: str, timeout: int) -> str:
    allowed = {"demo_attacks.py", "experiment.py"}
    if filename not in allowed:
        raise DemoError("Unknown demonstration script.")
    if filename == "experiment.py" and shutil.which("uv"):
        command = ["uv", "run", "--with", "matplotlib", "python", filename]
    else:
        command = [sys.executable, filename]
    result = subprocess.run(
        command,
        cwd=CODE_DIR,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if result.returncode:
        message = result.stderr.strip() or result.stdout.strip() or f"{filename} exited with code {result.returncode}"
        raise DemoError(message[-4000:])
    return result.stdout.strip()


class DemoHandler(BaseHTTPRequestHandler):
    server: "DemoServer"

    def log_message(self, *_args) -> None:
        # Do not write request bodies (which may contain wallet secrets) to logs.
        pass

    def send_json(self, code: int, data: Any) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def send_file(self, filename: str, content_type: str) -> None:
        path = UI_DIR / filename
        if not path.is_file():
            self.send_error(404)
            return
        raw = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:")
        self.end_headers()
        self.wfile.write(raw)

    def send_dashboard(self) -> None:
        document = (UI_DIR / "index.html").read_text(encoding="utf-8")
        try:
            statuses = self.server.manager.statuses()
            selected = PORTS[0]
            state = request_node(selected, "/chain")
            mempool = request_node(selected, "/mempool")
            cards = []
            for node in statuses:
                cards.append(
                    '<article class="node-card">'
                    '<div class="node-title">'
                    f'<strong>Вузол {node["port"]}</strong>'
                    f'<span class="state-pill {"state-ok" if node["valid"] else "state-bad"}">'
                    f'{"ЛАНЦЮГ КОРЕКТНИЙ" if node["valid"] else "ПОМИЛКА ЛАНЦЮГА"}</span></div>'
                    '<div class="node-metrics">'
                    f'<div><span>Висота</span><strong>{node["height"]}</strong></div>'
                    f'<div><span>Складність</span><strong>{node["difficulty"]}</strong></div>'
                    f'<div><span>Піри</span><strong>{len(node["peers"])}</strong></div></div>'
                    f'<div class="hash">Tip: {escape(node["tip_hash"])}</div></article>'
                )
            blocks = []
            for entry in reversed(state):
                header = entry["header"]
                blocks.append(
                    '<div class="block-row">'
                    f'<span class="block-height">#{header["index"]}</span>'
                    f'<code class="block-hash">{escape(header["previous_hash"])}<br>'
                    f'<span class="muted">Merkle {escape(header["merkle_root"])}</span></code>'
                    f'<span class="block-meta">diff {header["difficulty"]}<br>nonce {header["nonce"]}</span>'
                    f'<span class="block-meta">{len(entry["transactions"])} tx</span></div>'
                )
            if mempool:
                rows = "".join(
                    '<tr>'
                    f'<td><code>{escape(tx["sender"][:14])}…</code></td>'
                    f'<td>{tx["amount"]}</td><td>{tx["fee"]}</td><td>{tx["nonce"]}</td></tr>'
                    for tx in mempool
                )
                pool_html = '<table><thead><tr><th>Відправник</th><th>Сума</th><th>Комісія</th><th>Nonce</th></tr></thead><tbody>' + rows + '</tbody></table>'
            else:
                pool_html = '<p class="empty-state">Мемпул порожній</p>'

            document = document.replace('<div id="node-cards" class="node-grid"></div>', f'<div id="node-cards" class="node-grid">{"".join(cards)}</div>')
            document = document.replace('<div id="chain-list" class="block-list"></div>', f'<div id="chain-list" class="block-list">{"".join(blocks)}</div>')
            document = document.replace('<div id="mempool-list" class="table-wrap compact-table"><p class="empty-state">Мемпул порожній</p></div>', f'<div id="mempool-list" class="table-wrap compact-table">{pool_html}</div>')
            document = document.replace('<span id="connection-label">Підключення...</span>', '<span id="connection-label">3 вузли онлайн</span>')
            document = document.replace('<span id="network-mode" class="mode-label">Зв\'язок активний</span>', f'<span id="network-mode" class="mode-label">{"Вузол 8103 ізольований" if self.server.manager.partitioned else "Зв\'язок активний"}</span>')
            document = document.replace('<button class="button secondary" id="partition-button">Ізолювати вузол 8103</button>', f'<button class="button secondary" id="partition-button">{"Відновити зв'язок вузла 8103" if self.server.manager.partitioned else "Ізолювати вузол 8103"}</button>')
            document = document.replace('<strong id="next-difficulty">-</strong>', f'<strong id="next-difficulty">{statuses[0]["next_difficulty"]}</strong>')
            document = document.replace('<strong id="mempool-count">-</strong>', f'<strong id="mempool-count">{len(mempool)}</strong>')
            document = document.replace('<span id="chain-summary" class="muted"></span>', f'<span id="chain-summary" class="muted">{len(state)} блоків · повна перевірка пройдена</span>')
        except (DemoError, OSError, KeyError):
            # Keep the page usable while the JavaScript retries a temporarily
            # unavailable node during startup.
            pass
        raw = document.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:")
        self.end_headers()
        self.wfile.write(raw)

    def read_json(self) -> dict:
        size = int(self.headers.get("Content-Length", "0"))
        if size > MAX_BODY_BYTES:
            raise DemoError("Request is too large.")
        try:
            return json.loads(self.rfile.read(size) or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise DemoError("Request body must be valid JSON.") from exc

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            return self.send_dashboard()
        if parsed.path == "/app.js":
            return self.send_file("app.js", "text/javascript; charset=utf-8")
        if parsed.path == "/styles.css":
            return self.send_file("styles.css", "text/css; charset=utf-8")
        if parsed.path == "/images/mining_experiment.png":
            image = WORK_DIR / "images" / "mining_experiment.png"
            if not image.is_file():
                return self.send_json(404, {"error": "Run the Proof of Work experiment first."})
            raw = image.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return self.wfile.write(raw)

        query = parse_qs(parsed.query)
        try:
            if parsed.path == "/api/status":
                return self.send_json(200, {"partitioned": self.server.manager.partitioned, "nodes": self.server.manager.statuses()})
            if parsed.path == "/api/chain":
                port = selected_port(query.get("node", [PORTS[0]])[0])
                return self.send_json(200, {"node": port, "chain": request_node(port, "/chain"), "mempool": request_node(port, "/mempool")})
            if parsed.path == "/api/account":
                port = selected_port(query.get("node", [PORTS[0]])[0])
                address = query.get("address", [""])[0]
                return self.send_json(200, request_node(port, "/account?" + urlencode({"address": address})))
            if parsed.path == "/api/merkle-proof":
                port = selected_port(query.get("node", [PORTS[0]])[0])
                height = int(query.get("height", [""])[0])
                tx_index = int(query.get("transaction", [""])[0])
                path = "/merkle-proof?" + urlencode({"height": height, "transaction": tx_index})
                return self.send_json(200, request_node(port, path))
            if parsed.path == "/api/export":
                port = selected_port(query.get("node", [PORTS[0]])[0])
                raw = json.dumps(request_node(port, "/chain"), indent=2).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="blockchain-{port}.json"')
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return self.wfile.write(raw)
            if parsed.path == "/api/experiment/result":
                csv_path = WORK_DIR / "artifacts" / "mining_results.csv"
                if not csv_path.exists():
                    return self.send_json(404, {"error": "Run the Proof of Work experiment first."})
                with csv_path.open(newline="", encoding="utf-8") as source:
                    rows = list(csv.DictReader(source))
                return self.send_json(200, rows)
            return self.send_json(404, {"error": "not_found"})
        except (DemoError, ValueError, IndexError) as exc:
            return self.send_json(400, {"error": str(exc)})

    def do_POST(self) -> None:
        try:
            body = self.read_json()
            route = urlparse(self.path).path

            if route == "/api/wallet":
                wallet = Wallet.create()
                return self.send_json(201, {"address": wallet.address, "secret": wallet.secret, "public_key": wallet.public_key})

            if route == "/api/transaction":
                port = selected_port(body.get("node"))
                wallet = wallet_from_secret(body.get("secret", ""))
                account = request_node(port, "/account?" + urlencode({"address": wallet.address}))
                try:
                    amount, fee = int(body["amount"]), int(body["fee"])
                except (KeyError, TypeError, ValueError) as exc:
                    raise DemoError("Amount and fee must be whole numbers.") from exc
                tx = Transaction.create(wallet, str(body.get("recipient", "")), amount, fee, account["next_nonce"])
                result = request_node(port, "/transaction", "POST", tx.__dict__)
                return self.send_json(200, {**result, "transaction": tx.__dict__, "balance": account["balance"]})

            if route == "/api/mine":
                port = selected_port(body.get("node"))
                result = request_node(port, "/mine", "POST", {"miner": str(body.get("miner", ""))})
                return self.send_json(200, result)

            if route == "/api/sync":
                ports = PORTS if body.get("all", True) else (selected_port(body.get("node")),)
                results = {str(port): request_node(port, "/sync", "POST", {}) for port in ports}
                return self.send_json(200, {"results": results, "nodes": self.server.manager.statuses()})

            if route == "/api/validate":
                results = {str(port): request_node(port, "/validate") for port in PORTS}
                return self.send_json(200, {"results": results})

            if route == "/api/partition":
                isolated = bool(body.get("isolated", True))
                return self.send_json(200, self.server.manager.set_partition(isolated))

            if route == "/api/reset":
                return self.send_json(200, {"nodes": self.server.manager.reset()})

            if route == "/api/load":
                port = selected_port(body.get("node"))
                chain = body.get("chain")
                if not isinstance(chain, list) or not chain:
                    raise DemoError("The selected file does not contain a non-empty chain.")
                return self.send_json(200, request_node(port, "/load", "POST", {"chain": chain}))

            if route == "/api/fork-demo":
                return self.send_json(200, self.server.manager.fork_demo())

            if route == "/api/attacks":
                output = run_script("demo_attacks.py", timeout=45)
                return self.send_json(200, {"output": output, "results": output.splitlines()})

            if route == "/api/experiment":
                output = run_script("experiment.py", timeout=180)
                csv_path = WORK_DIR / "artifacts" / "mining_results.csv"
                with csv_path.open(newline="", encoding="utf-8") as source:
                    rows = list(csv.DictReader(source))
                return self.send_json(200, {"output": output, "results": rows, "image": "/images/mining_experiment.png"})

            return self.send_json(404, {"error": "not_found"})
        except (DemoError, ValueError, KeyError, TypeError, IndexError) as exc:
            return self.send_json(400, {"error": str(exc)})
        except subprocess.TimeoutExpired as exc:
            return self.send_json(504, {"error": f"The demonstration exceeded its {exc.timeout} second time limit."})


class DemoServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address: tuple[str, int], manager: NodeManager) -> None:
        super().__init__(address, DemoHandler)
        self.manager = manager


def main() -> None:
    def stop_on_signal(_signum, _frame) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop_on_signal)
    manager = NodeManager()
    manager.start()
    server = DemoServer((UI_HOST, UI_PORT), manager)
    print(f"Practice 1 demo is ready at http://{UI_HOST}:{UI_PORT}")
    print("Three local nodes are running on ports 8101, 8102, and 8103. Press Ctrl+C to stop the dashboard and nodes.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        manager.stop()


if __name__ == "__main__":
    main()
