from types import SimpleNamespace

from garmin_coach import setup_login


def test_interactive_reauthentication_updates_persistent_token_sink(monkeypatch, tmp_path):
    saved = []
    initialized = []
    monkeypatch.setenv("GARMINTOKENS", str(tmp_path / "tokens"))
    monkeypatch.setattr(setup_login.postgres, "enabled", lambda: True)
    monkeypatch.setattr(setup_login.postgres, "initialize", lambda: initialized.append(True))
    monkeypatch.setattr(
        setup_login.postgres, "write_asset", lambda path, data: saved.append((path, data))
    )
    monkeypatch.setattr("builtins.input", lambda _: "synthetic@example.test")
    monkeypatch.setattr(setup_login, "getpass", lambda _: "synthetic-password")
    api = SimpleNamespace(
        login=lambda _: None,
        client=SimpleNamespace(dumps=lambda: '{"synthetic":"refreshed"}'),
        get_full_name=lambda: "Synthetic athlete",
    )
    monkeypatch.setattr(setup_login, "Garmin", lambda **_: api)
    assert setup_login.main() == 0
    assert initialized == [True]
    assert saved == [("garmin/garmin_tokens.json", b'{"synthetic":"refreshed"}')]
