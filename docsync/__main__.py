"""Command line: ``python -m docsync serve | keygen | encrypt-config``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LOOPBACK = {"127.0.0.1", "localhost", "::1"}
SECRET_KEYS = {"token", "api_token", "client_secret"}


def _encrypt_tree(value, key: bytes):
    from docsync.security import crypto

    if isinstance(value, dict):
        return {
            k: (crypto.encrypt(key, v) if k in SECRET_KEYS and isinstance(v, str) and not v.startswith(crypto.PREFIX)
                else _encrypt_tree(v, key))
            for k, v in value.items()
        }
    return value


def cmd_keygen(args) -> int:
    from docsync.security import crypto

    out = Path(args.out)
    if out.exists():
        print(f"Refusing to overwrite {out.name}.", file=sys.stderr)
        return 2
    crypto.generate_key_file(out)
    print(f"Key file written to {out}. Keep it outside the repository.")
    return 0


def cmd_encrypt_config(args) -> int:
    from docsync.security import crypto

    key = crypto.load_key(Path(args.key))
    data = json.loads(Path(args.infile).read_text(encoding="utf-8"))
    Path(args.out).write_text(json.dumps(_encrypt_tree(data, key), indent=2), encoding="utf-8")
    print(f"Encrypted configuration written to {args.out}. Delete the plain file.")
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    from docsync.config import ConfigError, load_config
    from docsync.services import build_services
    from docsync.web.app import create_app

    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        print(f"Configuration problem: {exc}", file=sys.stderr)
        return 2
    if args.host not in LOOPBACK:
        print("Refusing to bind to a non-loopback address. This tool has no login.", file=sys.stderr)
        return 2
    svc = build_services(cfg)
    app = create_app(svc, autostart=True)
    print(f"Documentation Sync on http://{args.host}:{args.port}  (test mode: {cfg.test_mode})")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="docsync")
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="start the web application")
    s.add_argument("--config", default=None, help="path to config.json (or set DOCSYNC_CONFIG)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(func=cmd_serve)
    k = sub.add_parser("keygen", help="create an encryption key file")
    k.add_argument("--out", required=True)
    k.set_defaults(func=cmd_keygen)
    e = sub.add_parser("encrypt-config", help="encrypt secret values in a config file")
    e.add_argument("--key", required=True)
    e.add_argument("--in", dest="infile", required=True)
    e.add_argument("--out", required=True)
    e.set_defaults(func=cmd_encrypt_config)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
