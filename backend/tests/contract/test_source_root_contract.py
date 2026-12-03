"""Contract: the agent source follows the launcher's selection, safely.

A stale or invalid config must never redirect the agent to an arbitrary folder.
"""

from __future__ import annotations

import json

from backend import source_root


def test_falls_back_to_backend_repo_when_no_source(tmp_path, monkeypatch):
    cfg = tmp_path / "iris_config.json"
    cfg.write_text(json.dumps({"mode": "developer"}), encoding="utf-8")
    monkeypatch.setattr(source_root, "_CONFIG", cfg)
    assert source_root.get_source_root() == str(source_root._REPO_ROOT)


def test_uses_selected_git_checkout(tmp_path, monkeypatch):
    repo = tmp_path / "chosen"
    (repo / ".git").mkdir(parents=True)
    cfg = tmp_path / "iris_config.json"
    cfg.write_text(json.dumps({"active_source_path": str(repo)}), encoding="utf-8")
    monkeypatch.setattr(source_root, "_CONFIG", cfg)
    assert source_root.get_source_root() == str(repo)


def test_invalid_path_falls_back(tmp_path, monkeypatch):
    cfg = tmp_path / "iris_config.json"
    cfg.write_text(json.dumps({"active_source_path": str(tmp_path / "missing")}), encoding="utf-8")
    monkeypatch.setattr(source_root, "_CONFIG", cfg)
    assert source_root.get_source_root() == str(source_root._REPO_ROOT)


def test_source_info_never_returns_credentials(tmp_path, monkeypatch):
    repo = tmp_path / "chosen"
    (repo / ".git").mkdir(parents=True)
    cfg = tmp_path / "iris_config.json"
    cfg.write_text(json.dumps({
        "active_source_path": str(repo),
        "active_github_repo": "owner/repo",
        "token": "secret-should-not-appear",
    }), encoding="utf-8")
    monkeypatch.setattr(source_root, "_CONFIG", cfg)
    info = source_root.source_info()
    assert info["repo"] == "owner/repo"
    assert "secret-should-not-appear" not in json.dumps(info)
