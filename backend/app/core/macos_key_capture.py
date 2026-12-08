"""Capture WeChat 4.1.10+ SQLCipher keys on macOS with LLDB.

WeChat for Mac 4.1.10+ no longer keeps the ``x'<key><salt>'`` string in
process memory, so ``mach_vm_read`` scanning always returns zero candidates.
The derived database key only exists in registers while CommonCrypto is
initialising a database codec.  This module copies WeChat, ad-hoc signs the
copy with ``get-task-allow`` (keeping the original App Store entitlements that
are required for the app to start), launches it under LLDB and records the
keys at those CommonCrypto call sites.

The user must log in once in the temporary copy.  WeChat then opens every
database and the captured keys are matched to the local database salts.
"""

from __future__ import annotations

import hashlib
import hmac as hmac_mod
import json
import logging
import os
import plistlib
import re
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

logger = logging.getLogger(__name__)

LLDB = "/usr/bin/lldb"
WECHAT_APP = Path("/Applications/WeChat.app")
XWECHAT_FILES_DIR = Path.home() / (
    "Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files"
)
CAPTURE_ROOT = Path.home() / "Library/Application Support/Weix/key-capture"
DEBUG_APP = CAPTURE_ROOT / "WeChatDebug.app"
CAPTURE_FILE = CAPTURE_ROOT / "captured-keys.txt"
LLDB_LOG = CAPTURE_ROOT / "lldb.log"
HOOK_SCRIPT = CAPTURE_ROOT / "wechat_key_hook.py"
LLDB_COMMANDS = CAPTURE_ROOT / "lldb-commands.txt"
MARKER_FILE = CAPTURE_ROOT / "copy-marker.json"
DEBUG_COPY_RECIPE = 2

PAGE_SIZE = 4096
RESERVED_SIZE = 80
IV_SIZE = 16
SALT_SIZE = 16
HMAC_SIZE = 64

_PBKDF_RE = re.compile(
    r"\[PBKDF\].*?rounds=(\d+).*?pwlen=(\d+).*?rawkey=([0-9a-fA-F]{64})"
    r".*?salt=([0-9a-fA-F]{32})"
)
_AES_RE = re.compile(r"\[AESKEY\].*?len=(\d+).*?key=([0-9a-fA-F]{64})")


HOOK_SOURCE = r'''"""LLDB hook: capture WeChat SQLCipher keys from CommonCrypto."""
from __future__ import annotations

import lldb

OUT = r"__CAPTURE_FILE__"
_seen = set()


def _read_mem(proc, ptr, length):
    if not ptr or length <= 0 or length > 256:
        return None
    err = lldb.SBError()
    data = proc.ReadMemory(ptr, length, err)
    return data.hex() if err.Success() else None


def _log(tag, fields):
    line = "[" + tag + "] " + " ".join("%s=%s" % item for item in fields)
    if line in _seen:
        return
    _seen.add(line)
    try:
        with open(OUT, "a") as handle:
            handle.write(line + "\n")
    except OSError:
        pass
    print(line, flush=True)


def cryptor_bp(frame, bp_loc, internal_dict):
    proc = frame.GetThread().GetProcess()
    key_ptr = frame.FindRegister("x3").GetValueAsUnsigned()
    key_len = frame.FindRegister("x4").GetValueAsUnsigned()
    if key_ptr == 0 or key_len not in (16, 24, 32):
        return False
    key_hex = _read_mem(proc, key_ptr, int(key_len))
    if key_hex:
        _log("AESKEY", [("len", key_len), ("key", key_hex)])
    return False


def pbkdf_bp(frame, bp_loc, internal_dict):
    proc = frame.GetThread().GetProcess()
    pwd_ptr = frame.FindRegister("x1").GetValueAsUnsigned()
    pwd_len = frame.FindRegister("x2").GetValueAsUnsigned()
    salt_ptr = frame.FindRegister("x3").GetValueAsUnsigned()
    salt_len = frame.FindRegister("x4").GetValueAsUnsigned()
    rounds = frame.FindRegister("x6").GetValueAsUnsigned()
    if pwd_ptr == 0 or pwd_len == 0 or pwd_len > 64:
        return False
    pwd_hex = _read_mem(proc, pwd_ptr, int(pwd_len))
    salt_hex = _read_mem(proc, salt_ptr, int(salt_len)) if 0 < salt_len <= 32 else None
    if pwd_hex:
        _log("PBKDF", [
            ("rounds", rounds),
            ("pwlen", pwd_len),
            ("rawkey", pwd_hex),
            ("salt", salt_hex or "?"),
        ])
    return False


def hmac_bp(frame, bp_loc, internal_dict):
    proc = frame.GetThread().GetProcess()
    key_ptr = frame.FindRegister("x2").GetValueAsUnsigned()
    key_len = frame.FindRegister("x3").GetValueAsUnsigned()
    if key_ptr == 0 or key_len not in (16, 24, 32):
        return False
    key_hex = _read_mem(proc, key_ptr, int(key_len))
    if key_hex:
        _log("MACKEY", [("len", key_len), ("key", key_hex)])
    return False
'''


@dataclass
class CaptureResult:
    keys: dict[str, str] = field(default_factory=dict)
    db_storage: str = ""
    debug_app: str = ""
    capture_file: str = ""
    lldb_log: str = ""
    error: str = ""
    captured_lines: int = 0

    @property
    def ok(self) -> bool:
        return bool(self.keys) and not self.error


LogCallback = Callable[[str], None]


def _emit(log: LogCallback | None, message: str) -> None:
    logger.info(message)
    if log is not None:
        try:
            log(message)
        except Exception:
            pass


def _run(cmd: list[str], timeout: float = 120.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def find_db_storage() -> Path | None:
    """Return the most recently written WeChat ``db_storage`` directory."""
    if not XWECHAT_FILES_DIR.is_dir():
        return None
    newest: tuple[float, Path] | None = None
    for entry in XWECHAT_FILES_DIR.iterdir():
        storage = entry / "db_storage"
        if not storage.is_dir():
            continue
        message_db = storage / "message" / "message_0.db"
        if not message_db.is_file():
            continue
        try:
            stamp = message_db.stat().st_mtime
        except OSError:
            stamp = storage.stat().st_mtime
        if newest is None or stamp > newest[0]:
            newest = (stamp, storage)
    return newest[1] if newest else None


def build_debug_entitlements(original: dict | None) -> dict:
    """Keep App Store entitlements, remove sandbox, allow debugging.

    WeChat is an App Store sandboxed application.  Re-signing with only
    ``get-task-allow`` crashes on startup; removing the sandbox is required so
    the temporary copy can be launched without a provisioning profile, while
    the JIT/network/device entitlements must stay.
    """
    entitlements = dict(original or {})
    for key in (
        "com.apple.security.app-sandbox",
        "com.apple.security.application-groups",
        "com.apple.application-identifier",
        "com.apple.developer.team-identifier",
    ):
        entitlements.pop(key, None)
    entitlements["com.apple.security.get-task-allow"] = True
    entitlements.setdefault("com.apple.security.cs.allow-jit", True)
    entitlements.setdefault("com.apple.security.network.client", True)
    return entitlements


def _read_original_entitlements(app: Path) -> dict:
    try:
        result = _run(["codesign", "-d", "--entitlements", ":-", str(app)], timeout=30)
        if result.returncode == 0 and result.stdout.strip():
            return plistlib.loads(result.stdout.encode("utf-8")) or {}
    except Exception as exc:
        logger.debug("读取微信签名权限失败: %s", exc)
    return {}


def _write_entitlements(destination: Path, entitlements: dict) -> None:
    with destination.open("wb") as handle:
        plistlib.dump(entitlements, handle)


def _remove_signatures(app: Path) -> None:
    _run(["codesign", "--remove-signature", str(app)], timeout=60)
    for nested in app.rglob("*.app"):
        if nested == app:
            continue
        _run(["codesign", "--remove-signature", str(nested)], timeout=60)


def prepare_debug_copy(app: Path = WECHAT_APP) -> Path:
    """Create a debuggable WeChat copy, reusing it when it is still current."""
    if not app.is_dir():
        raise FileNotFoundError(f"未找到微信应用: {app}")
    CAPTURE_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(CAPTURE_ROOT, 0o700)
    except OSError:
        pass

    source = app.stat()
    marker = {}
    if MARKER_FILE.is_file():
        try:
            marker = json.loads(MARKER_FILE.read_text())
        except (OSError, ValueError):
            marker = {}
    if (
        DEBUG_APP.is_dir()
        and marker.get("mtime") == source.st_mtime
        and marker.get("recipe") == DEBUG_COPY_RECIPE
    ):
        verify = _run(["codesign", "--verify", "--deep", "--strict", str(DEBUG_APP)], timeout=60)
        if verify.returncode == 0:
            return DEBUG_APP
        shutil.rmtree(DEBUG_APP, ignore_errors=True)

    _emit(None, "正在复制微信为调试副本（约需数秒）...")
    shutil.rmtree(DEBUG_APP, ignore_errors=True)
    copied = _run(
        ["ditto", "--noextattr", "--noqtn", str(app), str(DEBUG_APP)],
        timeout=300,
    )
    if copied.returncode != 0:
        raise RuntimeError(f"复制微信失败: {copied.stderr.strip()}")

    _remove_signatures(DEBUG_APP)
    _run(["xattr", "-rc", str(DEBUG_APP)], timeout=120)
    entitlements = build_debug_entitlements(_read_original_entitlements(app))
    entitlements_path = CAPTURE_ROOT / "debug-entitlements.plist"
    _write_entitlements(entitlements_path, entitlements)
    signed = _run(
        [
            "codesign", "--force", "--deep", "--sign", "-",
            "--entitlements", str(entitlements_path), str(DEBUG_APP),
        ],
        timeout=300,
    )
    if signed.returncode != 0:
        raise RuntimeError(f"调试副本签名失败: {signed.stderr.strip()}")
    verified = _run(["codesign", "--verify", "--deep", "--strict", str(DEBUG_APP)], timeout=120)
    if verified.returncode != 0:
        raise RuntimeError(f"调试副本签名校验失败: {verified.stderr.strip()}")

    MARKER_FILE.write_text(json.dumps({
        "mtime": source.st_mtime,
        "recipe": DEBUG_COPY_RECIPE,
    }))
    return DEBUG_APP


def _write_hook_script() -> None:
    script = HOOK_SOURCE.replace("__CAPTURE_FILE__", str(CAPTURE_FILE).replace("\\", "\\\\"))
    HOOK_SCRIPT.write_text(script, encoding="utf-8")
    LLDB_COMMANDS.write_text(
        "\n".join(
            [
                f'command script import "{HOOK_SCRIPT}"',
                "break set -n CCCryptorCreate",
                "break command add -F wechat_key_hook.cryptor_bp",
                "break set -n CCKeyDerivationPBKDF",
                "break command add -F wechat_key_hook.pbkdf_bp",
                "break set -n CCHmacInit",
                "break command add -F wechat_key_hook.hmac_bp",
                "continue",
                "",
            ]
        ),
        encoding="utf-8",
    )
    for path in (CAPTURE_FILE, LLDB_LOG, HOOK_SCRIPT, LLDB_COMMANDS):
        try:
            path.touch(mode=0o600, exist_ok=True)
            os.chmod(path, 0o600)
        except OSError:
            pass


def _wechat_running() -> bool:
    check = _run(
        ["pgrep", "-f", "/Applications/WeChat.app/Contents/MacOS/WeChat"],
        timeout=5,
    )
    if check.returncode == 0:
        return True
    check = _run(["pgrep", "-f", "WeChatDebug.app/Contents/MacOS/WeChat"], timeout=5)
    return check.returncode == 0


def _quit_running_wechat() -> bool:
    """Quit installed/debug WeChat so the capture copy can take the slot."""
    if not _wechat_running():
        return True
    official = _run(
        ["pgrep", "-f", "/Applications/WeChat.app/Contents/MacOS/WeChat"],
        timeout=5,
    ).returncode == 0
    debug = _run(
        ["pgrep", "-f", "WeChatDebug.app/Contents/MacOS/WeChat"],
        timeout=5,
    ).returncode == 0
    # Only target the installed app when it is actually running:
    # `tell application` would launch WeChat just to quit it otherwise.
    if official:
        _run(["osascript", "-e", 'tell application "WeChat" to quit'], timeout=15)
    if debug:
        _run(["pkill", "-f", "WeChatDebug.app/Contents/MacOS/WeChat"], timeout=10)
    for _ in range(20):
        if not _wechat_running():
            return True
        time.sleep(0.25)
    return False


def _xor_3a(hex_salt: str) -> str:
    return bytes(b ^ 0x3A for b in bytes.fromhex(hex_salt)).hex()


def _verify_db_key(key: bytes, db_path: str) -> bool:
    """Verify a raw SQLCipher 4 key against page 1 of a database."""
    if len(key) != 32:
        return False
    try:
        with open(db_path, "rb") as handle:
            page1 = handle.read(PAGE_SIZE)
        if len(page1) < PAGE_SIZE:
            return False
        from Crypto.Cipher import AES

        salt = page1[:SALT_SIZE]
        iv = page1[PAGE_SIZE - RESERVED_SIZE:PAGE_SIZE - RESERVED_SIZE + IV_SIZE]
        encrypted = page1[SALT_SIZE:PAGE_SIZE - RESERVED_SIZE]
        decrypted = AES.new(key, AES.MODE_CBC, iv=iv).decrypt(encrypted)
        if decrypted[:16] == b"SQLite format 3\x00":
            return True
        mac_salt = bytes(b ^ 0x3A for b in salt)
        mac_key = hashlib.pbkdf2_hmac("sha512", key, mac_salt, 2, dklen=32)
        hmac_data = page1[SALT_SIZE:PAGE_SIZE - RESERVED_SIZE + IV_SIZE]
        stored = page1[PAGE_SIZE - HMAC_SIZE:PAGE_SIZE]
        digest = hmac_mod.new(mac_key, hmac_data, hashlib.sha512)
        digest.update((1).to_bytes(4, "little"))
        return digest.digest() == stored
    except Exception:
        return False


def parse_captured_keys(lines: Iterable[str]) -> tuple[dict[str, str], set[str]]:
    """Return ``(rounds=2 mac_salt -> rawkey, set(aeskeys))``."""
    salt_to_key: dict[str, str] = {}
    aes_keys: set[str] = set()
    for line in lines:
        pbkdf = _PBKDF_RE.search(line)
        if pbkdf:
            rounds, _length, rawkey, salt = pbkdf.groups()
            if int(rounds) == 2 and salt != "?":
                salt_to_key[salt.lower()] = rawkey.lower()
            continue
        aes = _AES_RE.search(line)
        if aes and int(aes.group(1)) == 32:
            aes_keys.add(aes.group(2).lower())
    return salt_to_key, aes_keys


def match_captured_keys(
    lines: Iterable[str],
    db_storage: Path,
    verify: Callable[[bytes, str], bool] = _verify_db_key,
) -> dict[str, str]:
    """Match captured keys to database files and verify page 1 of each."""
    salt_to_key, aes_keys = parse_captured_keys(lines)
    fallback = tuple(aes_keys)
    matched: dict[str, str] = {}
    for db_path in sorted(db_storage.rglob("*.db")):
        try:
            with open(db_path, "rb") as handle:
                file_salt = handle.read(SALT_SIZE).hex()
        except OSError:
            continue
        if len(file_salt) != SALT_SIZE * 2:
            continue
        candidates: list[str] = []
        direct = salt_to_key.get(file_salt)
        if direct:
            candidates.append(direct)
        xored = salt_to_key.get(_xor_3a(file_salt))
        if xored and xored not in candidates:
            candidates.append(xored)
        for key_hex in fallback:
            if key_hex not in candidates:
                candidates.append(key_hex)
        for key_hex in candidates:
            try:
                key = bytes.fromhex(key_hex)
            except ValueError:
                continue
            if verify(key, str(db_path)):
                matched[str(db_path.relative_to(db_storage))] = key_hex
                break
    return matched


def save_keys(keys: dict[str, str], destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".tmp")
    temporary.write_text(json.dumps(keys, indent=2, ensure_ascii=False))
    os.chmod(temporary, 0o600)
    temporary.replace(destination)


def _read_capture_lines() -> list[str]:
    try:
        return CAPTURE_FILE.read_text(errors="ignore").splitlines()
    except OSError:
        return []


def capture_keys(
    db_storage: Path | None = None,
    timeout: float = 300.0,
    stop_event: threading.Event | None = None,
    log: LogCallback | None = None,
    destination: Path | None = None,
) -> CaptureResult:
    """Run the debug copy and capture keys until the user logs in.

    The temporary WeChat copy is intentionally left running after capture so
    the existing GUI sender can use the same logged-in window.  The caller is
    responsible for telling the user to close it and reopen the official app.
    """
    result = CaptureResult()
    if not LLDB:
        result.error = "未找到 lldb"
        return result
    if not Path(LLDB).exists():
        result.error = "未找到 lldb，请安装 Xcode Command Line Tools"
        return result
    storage = db_storage or find_db_storage()
    if storage is None:
        result.error = "未找到微信数据库目录，请先在本机登录微信"
        return result
    result.db_storage = str(storage)
    destination = destination or (Path.home() / "Library/Application Support/Weix/data/all_keys.json")

    try:
        if not _quit_running_wechat():
            result.error = "请先完全退出微信（⌘Q），再点击获取密钥"
            return result
        debug_app = prepare_debug_copy()
        result.debug_app = str(debug_app)
        _write_hook_script()
        CAPTURE_FILE.write_text("")
        os.chmod(CAPTURE_FILE, 0o600)
        _emit(log, "启动调试副本，请在弹出的微信中完成登录（保持窗口打开）...")

        executable = debug_app / "Contents" / "MacOS" / "WeChat"
        process = subprocess.Popen(
            [str(executable)],
            cwd=str(executable.parent),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        # Freeze immediately so the first database cannot open before the
        # LLDB breakpoints are installed.
        try:
            os.kill(process.pid, signal.SIGSTOP)
        except OSError:
            pass

        lldb_log = LLDB_LOG.open("w")
        lldb = subprocess.Popen(
            [LLDB, "-b", "-p", str(process.pid), "-s", str(LLDB_COMMANDS)],
            stdout=lldb_log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

        deadline = time.monotonic() + max(timeout, 30.0)
        last_count = 0
        last_change = time.monotonic()
        matched: dict[str, str] = {}
        matched_message = False
        matched_contact = False
        while time.monotonic() < deadline:
            if stop_event is not None and stop_event.is_set():
                _emit(log, "已停止密钥捕获")
                break
            if lldb.poll() is not None:
                break
            lines = _read_capture_lines()
            if len(lines) != last_count:
                last_count = len(lines)
                last_change = time.monotonic()
                matched = match_captured_keys(lines, storage)
                matched_message = any(
                    Path(name).name.startswith("message_") or Path(name).name == "MSG.db"
                    for name in matched
                )
                matched_contact = any(
                    Path(name).name == "contact.db" for name in matched
                )
                if matched:
                    _emit(log, f"已匹配 {len(matched)} 个数据库密钥")
                if matched_message and matched_contact:
                    _emit(log, "消息库和联系人库密钥均已捕获")
                    break
            elif matched and time.monotonic() - last_change > 15.0:
                # The user finished logging in; stop after a quiet period.
                break
            time.sleep(1.0)

        try:
            lldb.terminate()
        except Exception:
            pass
        try:
            lldb.wait(timeout=5)
        except subprocess.TimeoutExpired:
            lldb.kill()
        lldb_log.close()

        lines = _read_capture_lines()
        result.captured_lines = len(lines)
        result.keys = match_captured_keys(lines, storage)
        if not result.keys:
            result.error = (
                "未捕获到密钥。请确认已在弹出的微信副本中完成登录，"
                "且捕获期间没有退出微信；也可以重新点击获取密钥再试。"
            )
            return result
        save_keys(result.keys, destination)
        # Do not leave a second plaintext copy of the keys/passphrases behind.
        for path in (CAPTURE_FILE, LLDB_LOG):
            try:
                path.unlink()
            except OSError:
                pass
        _emit(log, f"密钥已保存: {destination}（{len(result.keys)} 个数据库）")
        return result
    except Exception as exc:
        logger.warning("macOS 密钥捕获失败: %s", exc, exc_info=True)
        result.error = str(exc)
        return result


def load_saved_keys(path: Path | None = None) -> dict[str, str]:
    path = path or (Path.home() / "Library/Application Support/Weix/data/all_keys.json")
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
