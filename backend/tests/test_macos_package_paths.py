import sys
from pathlib import Path

from app.config import Config
from app.utils import paths


def frozen_mac(tmp_path, monkeypatch):
    bundle = tmp_path / "Weix.app" / "Contents" / "Resources"
    bundle.mkdir(parents=True)
    home = tmp_path / "user"
    home.mkdir()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(sys, "executable", str(bundle.parent / "MacOS" / "Weix"))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    return bundle, home / "Library" / "Application Support" / "Weix"


def test_frozen_mac_bootstraps_config_outside_readonly_app(tmp_path, monkeypatch):
    bundle, writable = frozen_mac(tmp_path, monkeypatch)
    (bundle / "config").mkdir()
    (bundle / "config" / "config.example.yaml").write_text("admin:\n  username: first-user\n")
    monkeypatch.delenv("WEIX_CONFIG", raising=False)

    config = Config.from_yaml()

    assert config.admin["username"] == "first-user"
    assert (writable / "config" / "config.yaml").is_file()
    assert not (bundle / "config" / "config.yaml").exists()


def test_frozen_mac_keeps_settings_and_data_across_app_relocation(tmp_path, monkeypatch):
    bundle, writable = frozen_mac(tmp_path, monkeypatch)
    (bundle / "config").mkdir()
    (bundle / "config" / "config.example.yaml").write_text("admin: {}\n")
    config_file = paths.get_config_dir() / "config.yaml"
    config_file.write_text("admin:\n  username: saved-user\n")
    (paths.get_data_dir() / "weix.db").write_bytes(b"existing-user-data")
    monkeypatch.setattr(sys, "executable", "/Applications/Weix.app/Contents/MacOS/Weix")

    assert paths.get_config_dir() / "config.yaml" == config_file
    assert config_file.read_text() == "admin:\n  username: saved-user\n"
    assert (paths.get_data_dir() / "weix.db").read_bytes() == b"existing-user-data"
    assert paths.get_base_dir() == writable


def test_frozen_windows_keeps_portable_executable_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Weix.exe"))
    assert paths.get_base_dir() == tmp_path


def test_frozen_mac_decrypted_databases_stay_in_writable_data_dir(tmp_path, monkeypatch):
    _bundle, writable = frozen_mac(tmp_path, monkeypatch)
    from app.core.db_reader_macos import MacOSDBReader

    assert MacOSDBReader._get_temp_dir() == str(writable / "data" / "tmp")
