"""Local runner for an installed checkout. One process per service, no cloud dependencies."""

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--provider", choices=["bybit", "binance", "kraken", "demo"], required=True
    )
    parser.add_argument("--market", choices=["spot", "perpetual"], default="spot")
    parser.add_argument(
        "--top",
        type=int,
        choices=range(1, 51),
        help="Use a ranked universe instead of BTC, ETH and SOL",
    )
    parser.add_argument("--poll", action="store_true")
    args = parser.parse_args()
    if args.provider == "kraken" and args.market != "spot":
        parser.error("Kraken adapter is spot only")
    root = Path(__file__).resolve().parent
    frontend = root / "frontend"
    node = shutil.which("node")
    next_js = frontend / "node_modules" / "next" / "dist" / "bin" / "next"
    if (
        not node
        or not next_js.exists()
        or not (frontend / ".next" / "BUILD_ID").exists()
    ):
        parser.error(
            "Install Node 24 and run npm --prefix frontend ci and npm --prefix frontend run build first"
        )
    for port in (3000, 8000):
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                parser.error(
                    f"Port {port} is already occupied. Stop the previous service first."
                )
    env = dict(
        os.environ,
        FEED="demo" if args.provider == "demo" else "live",
        CRYPTO_PROVIDERS=args.provider,
        CRYPTO_MARKET=args.market,
        CRYPTO_TOP=str(args.top or 3),
        CRYPTO_SYMBOLS="" if args.top else "BTC,ETH,SOL",
        CRYPTO_STREAMING=str(not args.poll),
    )
    children = []

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        children.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "scanner.api:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8000",
                ],
                cwd=root,
                env=env,
            )
        )
        children.append(
            subprocess.Popen(
                [
                    node,
                    str(next_js),
                    "start",
                    "--hostname",
                    "127.0.0.1",
                    "--port",
                    "3000",
                ],
                cwd=frontend,
            )
        )
        print(
            "Dashboard http://127.0.0.1:3000 — Ctrl+C stops both services.", flush=True
        )
        while all(child.poll() is None for child in children):
            time.sleep(0.5)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    sys.exit(main())
