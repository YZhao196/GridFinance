"""Where the store lives, and why an installed wheel must not use site-packages."""

from pathlib import Path

from finance_tool import paths


def _package(root: Path) -> Path:
    pkg = root / "finance_tool"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    return pkg


def test_a_checkout_keeps_its_data_beside_the_package(monkeypatch, tmp_path):
    root = tmp_path / "repo"
    pkg = _package(root)
    (root / "pyproject.toml").write_text("[project]\nname = 'x'\n")
    monkeypatch.setattr(paths, "_user_data_root", lambda: tmp_path / "never")
    assert paths._source_or_user_root(pkg) == root


def test_a_git_checkout_without_pyproject_still_counts(monkeypatch, tmp_path):
    root = tmp_path / "repo"
    pkg = _package(root)
    (root / ".git").mkdir()
    monkeypatch.setattr(paths, "_user_data_root", lambda: tmp_path / "never")
    assert paths._source_or_user_root(pkg) == root


def test_an_installed_wheel_uses_the_user_data_folder(monkeypatch, tmp_path):
    pkg = _package(tmp_path / "site-packages")
    user = tmp_path / "user"
    monkeypatch.setattr(paths, "_user_data_root", lambda: user)
    # An upgrade or uninstall owns site-packages; the store must not live there.
    assert paths._source_or_user_root(pkg) == user


def test_the_cloud_sync_warning_follows_the_actual_data_path(tmp_path):
    assert paths.data_warning(tmp_path) == ""
    assert "cloud-synced" in paths.data_warning(tmp_path / "OneDrive" / "Finance Tool")
