"""Render actual attack/network execution transcripts as readable screenshots."""
from html import escape
from pathlib import Path
import subprocess
import tempfile

work = Path(__file__).resolve().parent.parent
images = work / "images"
images.mkdir(exist_ok=True)
artifacts = work / "artifacts"
attacks = (artifacts / "attack_results.txt").read_text(encoding="utf-8").splitlines()
network = (artifacts / "network_demo.txt").read_text(encoding="utf-8").splitlines()

def screenshot(filename: str, title: str, lines: list[str]) -> None:
    page = f"""<!doctype html><html lang="uk"><meta charset="utf-8"><style>
    body{{background:#101820;color:#d8f3dc;font:20px monospace;padding:48px}}h1{{color:#95d5b2;font: bold 26px sans-serif}}
    pre{{white-space:pre-wrap;background:#172a3a;padding:28px;border-left:5px solid #52b788;line-height:1.6}}
    </style><h1>{escape(title)}</h1><pre>{escape(chr(10).join(lines))}</pre></html>"""
    source = artifacts / f"{filename}.html"
    source.write_text(page, encoding="utf-8")
    target = images / f"{filename}.png"
    with tempfile.TemporaryDirectory(prefix="firefox-evidence-") as profile:
        height = 900 if len(lines) > 1 else 420
        subprocess.run(["firefox", "--headless", "-no-remote", "-profile", profile,
                        "--screenshot", str(target), "--window-size", f"1280,{height}", source.as_uri()],
                       check=True, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not target.is_file() or target.stat().st_size == 0:
        raise RuntimeError(f"Firefox did not create screenshot: {target}")

for index, line in enumerate(attacks, 1):
    screenshot(f"attack_{index}", f"Перевірка відхилення атаки {index}", [line])
screenshot("network_sync_fork", "Синхронізація трьох вузлів і розв'язання розгалуження", network)
