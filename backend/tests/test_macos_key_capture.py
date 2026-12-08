import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core.db_reader_macos import MacOSDBReader
from app.core.macos_key_capture import (
    build_debug_entitlements,
    match_captured_keys,
    parse_captured_keys,
)


def _salt_hex(index: int) -> str:
    return bytes([index] * 16).hex()


def _xor_3a(salt_hex: str) -> str:
    return bytes(byte ^ 0x3A for byte in bytes.fromhex(salt_hex)).hex()


def _write_db(path, salt_hex: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes.fromhex(salt_hex) + b"\x00" * 64)


def test_debug_entitlements_keep_app_store_capabilities_but_drop_sandbox():
    """Re-signing must keep JIT/network, but sandbox breaks direct launching."""
    original = {
        "com.apple.security.app-sandbox": True,
        "com.apple.security.application-groups": ["TEAM.bundle"],
        "com.apple.application-identifier": "TEAM.bundle",
        "com.apple.developer.team-identifier": "TEAM",
        "com.apple.security.cs.allow-jit": True,
        "com.apple.security.network.client": True,
    }

    result = build_debug_entitlements(original)

    assert result["com.apple.security.get-task-allow"] is True
    assert result["com.apple.security.cs.allow-jit"] is True
    assert result["com.apple.security.network.client"] is True
    assert "com.apple.security.app-sandbox" not in result
    assert "com.apple.security.application-groups" not in result
    assert "com.apple.application-identifier" not in result
    assert "com.apple.developer.team-identifier" not in result


def test_parse_capture_uses_only_rounds_two_keys():
    lines = [
        f"[PBKDF] rounds=256000 pwlen=32 rawkey={'a' * 64} salt={_salt_hex(1)}",
        f"[PBKDF] rounds=2 pwlen=32 rawkey={'b' * 64} salt={_salt_hex(2)}",
        f"[AESKEY] len=32 key={'c' * 64}",
        f"[AESKEY] len=16 key={'d' * 64}",
    ]

    salt_to_key, aes_keys = parse_captured_keys(lines)

    assert salt_to_key == {_salt_hex(2): "b" * 64}
    assert aes_keys == {"c" * 64}


def test_match_captured_keys_maps_direct_and_xor_salts(tmp_path):
    message_salt = _salt_hex(1)
    contact_salt = _salt_hex(2)
    _write_db(tmp_path / "message" / "message_0.db", message_salt)
    _write_db(tmp_path / "contact" / "contact.db", contact_salt)
    lines = [
        f"[PBKDF] rounds=2 pwlen=32 rawkey={'1' * 64} salt={_xor_3a(message_salt)}",
        f"[PBKDF] rounds=2 pwlen=32 rawkey={'2' * 64} salt={contact_salt}",
    ]
    verified: set[tuple[str, str]] = set()

    def verify(key: bytes, db_path: str) -> bool:
        pair = (key.hex(), os.path.basename(db_path))
        if pair in {("1" * 64, "message_0.db"), ("2" * 64, "contact.db")}:
            verified.add(pair)
            return True
        return False

    matched = match_captured_keys(lines, tmp_path, verify=verify)

    assert matched == {
        "contact/contact.db": "2" * 64,
        "message/message_0.db": "1" * 64,
    }
    assert verified == {("1" * 64, "message_0.db"), ("2" * 64, "contact.db")}


def test_match_captured_keys_falls_back_to_aeskey_and_drops_unverified(tmp_path):
    salt = _salt_hex(3)
    _write_db(tmp_path / "message" / "message_0.db", salt)
    lines = [f"[AESKEY] len=32 key={'3' * 64}"]

    matched = match_captured_keys(
        lines,
        tmp_path,
        verify=lambda key, db_path: False,
    )

    assert matched == {}


def test_select_wal_frames_ignores_stale_generations():
    """WeChat reuses the WAL; only the largest committed size is current."""
    frames = [
        (1, 0, 10, 20, 0),
        (2, 0, 10, 20, 1),
        (3, 90, 10, 20, 2),   # current generation commit
        (4, 0, 30, 40, 3),
        (5, 80, 30, 40, 4),   # stale generation
        (6, 0, 50, 60, 5),
        (7, 70, 50, 60, 6),   # older stale generation
    ]

    selected, final_size = MacOSDBReader._select_wal_frames(frames)

    assert final_size == 90
    assert [frame[0] for frame in selected] == [1, 2, 3]


def test_select_wal_frames_without_commit_returns_nothing():
    assert MacOSDBReader._select_wal_frames(
        [(1, 0, 1, 2, 0), (2, 0, 1, 2, 1)]
    ) == ([], 0)
