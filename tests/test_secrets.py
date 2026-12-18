import base64
import json
import os
import stat
import subprocess

import pytest

from finance_tool.store import secrets as secretstore
from finance_tool.store.secrets import (
    REDACTED,
    SECRET_KEYS,
    Secrets,
    SecretStorageError,
    load_secrets,
    redact,
    save_secrets,
)


class _Keychain:
    """The three `security` commands this app uses, backed by a dict."""

    def __init__(self, fail_write: bool = False):
        self.items: dict[str, str] = {}
        self.fail_write = fail_write
        self.calls: list[list[str]] = []

    def run(self, args: list[str]) -> subprocess.CompletedProcess:
        self.calls.append(args)
        command = args[1]
        flag = lambda name: args[args.index(name) + 1]
        if command == "add-generic-password":
            if self.fail_write:
                return subprocess.CompletedProcess(args, 1, "", "denied")
            self.items[flag("-a")] = flag("-w")
            return subprocess.CompletedProcess(args, 0, "", "")
        if command == "find-generic-password":
            if flag("-a") in self.items:
                return subprocess.CompletedProcess(args, 0, self.items[flag("-a")] + "\n", "")
            return subprocess.CompletedProcess(args, 44, "", "not found")
        if command == "delete-generic-password":
            self.items.pop(flag("-a"), None)
            return subprocess.CompletedProcess(args, 0, "", "")
        raise AssertionError(f"unexpected security command {command}")


def _use_keychain(monkeypatch, fail_write: bool = False) -> _Keychain:
    keychain = _Keychain(fail_write=fail_write)
    monkeypatch.setattr(secretstore, "_security_path", lambda: "/usr/bin/security")
    monkeypatch.setattr(secretstore, "_run_security", keychain.run)
    return keychain


def test_load_of_a_missing_file_is_empty(tmp_path):
    assert load_secrets(tmp_path / "secrets.json") == Secrets()


def test_round_trip_keeps_the_credential_but_encrypts_it_at_rest(tmp_path):
    path = tmp_path / "secrets.json"
    credential = "https://user:pw@bridge.example/access"
    save_secrets(Secrets(feed_redbark=credential), path)

    loaded = load_secrets(path)

    assert loaded.feed_redbark == credential
    stored = json.loads(path.read_text())["feed_redbark"]
    # Windows seals with DPAPI, macOS stores only a Keychain reference, and platforms
    # with neither fall back to the clearly-marked `plain:` form.
    assert stored.startswith(("dpapi:", "keychain:", "plain:"))
    # The plaintext must not be lying in the file under any encoding.
    assert credential not in path.read_text()


def test_revoking_is_a_delete_and_leaves_no_residue(tmp_path):
    path = tmp_path / "secrets.json"
    save_secrets(Secrets(feed_redbark="https://x"), path)
    assert path.exists()

    save_secrets(Secrets(), path)

    # §13: "a removed credential leaves no residue in the store."
    assert not path.exists()


def test_a_corrupt_secrets_file_is_not_a_credential_and_is_never_logged(tmp_path, capsys):
    path = tmp_path / "secrets.json"
    path.write_text("{ not json", encoding="utf-8")

    loaded = load_secrets(path)

    assert loaded.feed_redbark is None
    captured = capsys.readouterr()
    assert "not json" not in captured.out + captured.err


def test_repr_never_contains_the_credential():
    secrets = Secrets(feed_redbark="https://user:hunter2@bridge.example/access")
    text = repr(secrets)
    assert "hunter2" not in text
    assert "bridge.example" not in text
    assert "feed_redbark" in text
    assert repr(Secrets()) == "Secrets(empty)"


def test_redact_hides_a_present_credential():
    assert redact("https://secret") == REDACTED
    assert redact(None) == ""
    assert redact("") == ""


def test_unknown_secret_keys_are_refused():
    secrets = Secrets()
    with pytest.raises(KeyError):
        secrets.set("bank_password", "hunter2")


def test_there_is_no_field_for_a_bank_password():
    """§13: the bank password is never stored, and never entered into this app."""
    fields = set(Secrets().__dataclass_fields__)
    assert not any("password" in name for name in fields)
    assert set(SECRET_KEYS) == {
        "llm_anthropic", "llm_openai", "llm_deepseek", "llm_openrouter",
        "llm_custom", "feed_redbark", "app_pin_hash", "layout_sync",
    }


def test_a_legacy_plaintext_file_is_still_read(tmp_path):
    """The file predates encryption: refusing it would silently unconfigure a sync."""
    path = tmp_path / "secrets.json"
    path.write_text(json.dumps({"feed_redbark": "https://legacy"}), encoding="utf-8")

    assert load_secrets(path).feed_redbark == "https://legacy"


def test_an_undecryptable_value_is_absent_not_an_error(tmp_path):
    """Ciphertext from another Windows account is unconfigured, not a crash."""
    path = tmp_path / "secrets.json"
    path.write_text(json.dumps({"llm_anthropic": "dpapi:not-base64!!"}), encoding="utf-8")

    loaded = load_secrets(path)

    assert loaded.llm_anthropic is None
    assert loaded.has("llm_anthropic") is False


def test_every_known_key_round_trips_and_can_be_revoked(tmp_path):
    path = tmp_path / "secrets.json"
    secrets = Secrets()
    for number, key in enumerate(SECRET_KEYS):
        secrets.set(key, f"value-{number}")
    save_secrets(secrets, path)

    loaded = load_secrets(path)
    for number, key in enumerate(SECRET_KEYS):
        assert getattr(loaded, key) == f"value-{number}"

    loaded.revoke("llm_openai")
    save_secrets(loaded, path)
    reread = load_secrets(path)
    assert reread.llm_openai is None
    assert reread.llm_anthropic == "value-0"


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes are not meaningful on Windows")
def test_the_file_is_readable_only_by_its_owner(tmp_path):
    path = tmp_path / "secrets.json"
    save_secrets(Secrets(feed_redbark="https://x"), path)
    mode = stat.S_IMODE(path.stat().st_mode)
    assert mode == 0o600


def test_extra_keys_survive_a_round_trip_without_being_exported_nowhere():
    secrets = Secrets(extra={"future_key": "value"})
    assert secrets.to_dict() == {"future_key": "value"}
    assert Secrets.from_dict({"future_key": "value"}).extra == {"future_key": "value"}


def test_removed_feed_credentials_are_dropped_on_the_next_save(tmp_path):
    path = tmp_path / "secrets.json"
    path.write_text(json.dumps({
        "simplefin_access_url": "old", "feed_banksync": "old-key",
        "feed_redbark": "keep",
    }), encoding="utf-8")

    loaded = load_secrets(path)
    save_secrets(loaded, path)
    stored = json.loads(path.read_text())

    assert loaded.feed_redbark == "keep"
    assert loaded.extra == {}
    assert "simplefin_access_url" not in stored
    assert "feed_banksync" not in stored


def test_an_undecryptable_value_is_reported_not_treated_as_absent():
    loaded = Secrets.from_dict({"llm_openai": "dpapi:AAAA"})

    assert loaded.llm_openai is None
    assert "llm_openai" in loaded.broken
    assert loaded.has("llm_openai") is False


def test_a_plaintext_fallback_is_reported():
    stored = "plain:" + base64.b64encode(b"dev-key").decode("ascii")
    loaded = Secrets.from_dict({"llm_openai": stored})

    assert loaded.llm_openai == "dev-key"
    assert "llm_openai" in loaded.plaintext


# ----------------------------------------------------------------- macOS Keychain


def test_macos_stores_the_credential_in_the_keychain_not_the_file(tmp_path, monkeypatch):
    keychain = _use_keychain(monkeypatch)
    path = tmp_path / "secrets.json"

    save_secrets(Secrets(feed_redbark="https://secret.example/key"), path)

    stored = json.loads(path.read_text())
    assert stored["feed_redbark"] == "keychain:feed_redbark"
    assert keychain.items["feed_redbark"] == "https://secret.example/key"
    assert "secret.example" not in path.read_text()
    assert load_secrets(path).feed_redbark == "https://secret.example/key"


def test_macos_revoking_deletes_the_keychain_item(tmp_path, monkeypatch):
    keychain = _use_keychain(monkeypatch)
    path = tmp_path / "secrets.json"
    save_secrets(Secrets(feed_redbark="https://secret.example/key"), path)

    loaded = load_secrets(path)
    loaded.revoke("feed_redbark")
    save_secrets(loaded, path)

    assert "feed_redbark" not in keychain.items
    assert not path.exists(), "revoking the last credential leaves no file"


def test_macos_an_unreadable_keychain_item_is_reported(tmp_path, monkeypatch):
    _use_keychain(monkeypatch)
    loaded = Secrets.from_dict({"llm_openai": "keychain:llm_openai"})

    assert loaded.llm_openai is None
    assert "llm_openai" in loaded.broken


def test_macos_refuses_to_downgrade_when_the_keychain_fails(tmp_path, monkeypatch):
    _use_keychain(monkeypatch, fail_write=True)
    path = tmp_path / "secrets.json"

    with pytest.raises(SecretStorageError):
        save_secrets(Secrets(feed_redbark="https://secret.example/key"), path)

    assert not path.exists()


def test_macos_migrates_a_legacy_plaintext_value_to_the_keychain(tmp_path, monkeypatch):
    keychain = _use_keychain(monkeypatch)
    path = tmp_path / "secrets.json"
    path.write_text(json.dumps({
        "feed_redbark": "plain:" + base64.b64encode(b"legacy").decode("ascii")}),
        encoding="utf-8")

    loaded = load_secrets(path)
    save_secrets(loaded, path)

    assert json.loads(path.read_text())["feed_redbark"] == "keychain:feed_redbark"
    assert keychain.items["feed_redbark"] == "legacy"


def test_saving_keeps_credentials_that_could_not_be_decrypted(tmp_path):
    path = tmp_path / "secrets.json"
    ok = "plain:" + base64.b64encode(b"k").decode()
    path.write_text(json.dumps({"llm_openai": "dpapi:AAAA", "llm_anthropic": ok}),
                    encoding="utf-8")
    loaded = load_secrets(path)
    assert loaded.broken == {"llm_openai"}

    loaded.set("llm_custom", "c")
    save_secrets(loaded, path)

    assert json.loads(path.read_text(encoding="utf-8"))["llm_openai"] == "dpapi:AAAA"
    loaded = load_secrets(path)
    loaded.revoke("llm_openai")
    save_secrets(loaded, path)
    assert "llm_openai" not in json.loads(path.read_text(encoding="utf-8"))


def test_saving_over_an_unparseable_file_keeps_a_backup(tmp_path):
    path = tmp_path / "secrets.json"
    path.write_text("{garbage", encoding="utf-8")
    loaded = load_secrets(path)
    loaded.set("llm_custom", "c")

    save_secrets(loaded, path)

    assert (tmp_path / "secrets.json.bak").read_text(encoding="utf-8") == "{garbage"
