from __future__ import annotations

import json

from docsync.__main__ import main
from docsync.config import load_config


def test_keygen_encrypt_config_then_load(tmp_path, capsys):
    key = tmp_path / "docsync.key"
    assert main(["keygen", "--out", str(key)]) == 0
    assert main(["keygen", "--out", str(key)]) == 2  # never overwrites a key

    plain = tmp_path / "plain.json"
    plain.write_text(
        json.dumps({"github": {"owner": "o", "repo": "r", "branch": "main", "token": "tok-123"}}), encoding="utf-8"
    )
    enc = tmp_path / "config.json"
    assert main(["encrypt-config", "--key", str(key), "--in", str(plain), "--out", str(enc)]) == 0
    text = enc.read_text(encoding="utf-8")
    assert "tok-123" not in text and "enc:" in text
    cfg = load_config(enc, env={"DOCSYNC_KEY_FILE": str(key)})
    assert cfg.github["token"] == "tok-123"
    out = capsys.readouterr().out
    assert "tok-123" not in out


def test_serve_refuses_non_loopback_bind(tmp_path, capsys):
    cfg = tmp_path / "config.json"
    cfg.write_text(
        json.dumps({"github": {"owner": "o", "repo": "r", "branch": "main", "token": "t"}}), encoding="utf-8"
    )
    assert main(["serve", "--config", str(cfg), "--host", "0.0.0.0"]) == 2
    assert "non-loopback" in capsys.readouterr().err
