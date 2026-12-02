import json
import threading
import unittest
from urllib.request import Request, urlopen

from blockchain import Transaction, Wallet
from demo_ui import DemoError, DemoServer, selected_port, wallet_from_secret


class DemoUiTests(unittest.TestCase):
    def test_wallet_secret_reconstructs_signing_identity(self):
        original = Wallet.create()
        reconstructed = wallet_from_secret(original.secret)
        tx = Transaction.create(reconstructed, Wallet.create().address, 2, 1, 0)
        self.assertEqual(reconstructed.address, original.address)
        self.assertTrue(tx.verify_signature())

    def test_invalid_wallet_secret_is_rejected(self):
        with self.assertRaises(DemoError):
            wallet_from_secret("not-a-private-key")

    def test_only_local_demo_nodes_can_be_selected(self):
        self.assertEqual(selected_port("8102"), 8102)
        for invalid in ("80", "example.com", None):
            with self.subTest(invalid=invalid), self.assertRaises(DemoError):
                selected_port(invalid)

    def start_test_server(self):
        class FakeManager:
            partitioned = False

            def statuses(self):
                return [
                    {"port": port, "height": 0, "difficulty": 1, "next_difficulty": 1,
                     "peers": [], "valid": True, "mempool": 0, "tip_hash": "0" * 64}
                    for port in (8101, 8102, 8103)
                ]

        server = DemoServer(("127.0.0.1", 0), FakeManager())
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def test_browser_page_is_served_by_local_dashboard(self):
        server = self.start_test_server()
        with urlopen(f"http://127.0.0.1:{server.server_port}/", timeout=2) as response:
            html = response.read().decode("utf-8")
        self.assertIn("Стан вузлів", html)
        self.assertIn("/app.js", html)

    def test_wallet_endpoint_returns_a_signable_wallet(self):
        server = self.start_test_server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/wallet",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            payload = json.loads(response.read())
        restored = wallet_from_secret(payload["secret"])
        self.assertEqual(restored.address, payload["address"])


if __name__ == "__main__":
    unittest.main()
