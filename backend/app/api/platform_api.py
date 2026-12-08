"""平台相关 API：联系人列表、群聊列表、数据库状态、macOS 密钥捕获。"""

import asyncio
import json
import os
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.auth import verify_token
from app.config import get_config
from app.core.platform import Platform
from app.utils.paths import get_data_dir

router = APIRouter(
    prefix="/api/platform",
    tags=["platform"],
    dependencies=[Depends(verify_token)],
)

# --- macOS key capture (WeChat 4.1.10+) ---
_capture_lock = threading.RLock()
_capture_state: dict = {
    "running": False,
    "started_at": 0.0,
    "finished_at": 0.0,
    "log": [],
    "keys": 0,
    "error": "",
    "db_storage": "",
    "debug_app": "",
    "stop": None,
}


def _append_capture_log(message: str) -> None:
    with _capture_lock:
        lines = _capture_state["log"]
        lines.append(message)
        if len(lines) > 200:
            del lines[:-200]


def _capture_snapshot() -> dict:
    with _capture_lock:
        saved_keys = 0
        cache = get_data_dir() / "all_keys.json"
        if cache.exists():
            try:
                saved_keys = len(json.loads(cache.read_text()))
            except (OSError, ValueError):
                saved_keys = 0
        return {
            "running": _capture_state["running"],
            "started_at": _capture_state["started_at"],
            "finished_at": _capture_state["finished_at"],
            "log": list(_capture_state["log"])[-80:],
            "keys": _capture_state["keys"],
            "saved_keys": saved_keys,
            "error": _capture_state["error"],
            "db_storage": _capture_state["db_storage"],
            "debug_app": _capture_state["debug_app"],
        }


def _normalize_db_key_path(path: str) -> str:
    return path.replace("\\", "/").lower()


def _key_matches_db_path(key_path: str, full_path: str) -> bool:
    normalized_key = _normalize_db_key_path(key_path)
    normalized_full = _normalize_db_key_path(full_path)
    basename = os.path.basename(full_path)
    if "/" in normalized_key:
        return normalized_full.endswith(normalized_key)
    return os.path.normcase(key_path) == os.path.normcase(basename)


@router.get("/contacts")
async def list_contacts(
    type: str = Query("all", pattern="^(all|contacts|chatrooms)$"),
    search: str = Query("", description="搜索关键词，为空则返回全部"),
):
    """获取微信联系人/群聊列表。

    从微信本地数据库读取，如果数据库不可用则返回空列表。

    Args:
        type: 返回类型。all=全部, contacts=联系人, chatrooms=仅群聊
        search: 模糊搜索昵称、备注、wxid。为空返回全部。
    """
    platform = Platform.get()
    contacts: list[dict] = []
    chatrooms: list[dict] = []
    error = ""
    hint = ""

    try:
        extractor = platform.key_extractor
        # macOS 加载缓存密钥，Windows 加载缓存或重新提取
        if hasattr(extractor, "load_keys"):
            keys = extractor.load_keys()
        else:
            keys = getattr(extractor, "_keys", {})

        if not keys:
            # 尝试从 all_keys.json 手动加载
            import json
            cache = get_data_dir() / "all_keys.json"
            if cache.exists():
                with open(cache) as f:
                    keys = json.load(f)

        if hasattr(extractor, "select_account_keys"):
            keys = extractor.select_account_keys(extractor.validate_cached_keys(keys))

        if not keys:
            if platform.is_windows:
                error = "Windows 微信数据库密钥暂不可用；请确认微信已登录，等待本机重新提取，或在本机 .env 设置 WEIX_WECHAT_DB_KEY"
            else:
                error = "联系人数据库密钥暂不可用，请检查微信登录状态和本机提取权限"
        else:
            from app.core.db_reader_macos import MacOSDBReader
            from app.core.db_reader_windows import WindowsDBReader

            if platform.is_macos:
                reader = MacOSDBReader()
            else:
                reader = WindowsDBReader()

            # 查找并匹配数据库
            def _find_db_key(target: str) -> tuple[str | None, str | None]:
                """在 all_dbs 中查找匹配 target 的数据库路径和密钥。

                target 可以是完整路径后缀 (如 'contact/contact.db')
                或文件名 (如 'message_0.db')。
                """
                if hasattr(reader, "find_database_files"):
                    for full_path in all_dbs:
                        for key_path, hex_key in keys.items():
                            if _key_matches_db_path(key_path, full_path):
                                if target in key_path or target in os.path.basename(full_path):
                                    return full_path, hex_key
                return None, None

            # 收集所有 DB 文件
            all_dbs: list[str] = []
            if hasattr(reader, "find_database_files"):
                all_dbs = reader.find_database_files()

            # 联系人和群聊从 contact.db 读取
            contact_db_path, contact_key = _find_db_key("contact.db")
            if not contact_db_path:
                # legacy fallback
                contact_db_path = extractor._find_msg_db() if hasattr(extractor, "_find_msg_db") else None
                contact_key = keys.get("MSG", "")

            result = _find_db_key("message_0.db")
            if not result[0]:
                result = _find_db_key("MSG.db")
            msg_db_path, msg_key = result
            if not msg_db_path:
                # legacy fallback (Windows)
                msg_db_path = extractor._find_msg_db() if hasattr(extractor, "_find_msg_db") else None
                msg_key = keys.get("MSG", list(keys.values())[0] if keys else "")

            if not msg_key:
                msg_key = list(keys.values())[0] if keys else ""
            if not contact_key:
                contact_key = list(keys.values())[0] if keys else ""

            if contact_key and contact_db_path:
                try:
                    if reader.open_db(contact_db_path, bytes.fromhex(contact_key)):
                        if type in ("all", "contacts"):
                            contacts = reader.get_contacts()
                        if type in ("all", "chatrooms"):
                            chatrooms = reader.get_chatrooms()
                    else:
                        error = "联系人数据库密钥校验失败，数据库未打开；请核对登录账号、本机密钥缓存及微信版本"
                        hint = "微信登录成功不代表数据库密钥有效，请查看启动日志中的密钥验证与重新提取结果"
                except Exception as e:
                    error = f"联系人数据库解密失败: {e}"
                finally:
                    if hasattr(reader, "close"):
                        reader.close()
            elif not contact_db_path:
                error = "联系人数据库或对应密钥不可用 (contact.db)"
    except Exception as e:
        error = str(e)

    ready = not error
    # 服务端模糊搜索过滤
    s = search.strip().lower()
    if s:
        contacts = [
            c for c in contacts
            if s in (c.get("nickname", "") or "").lower()
            or s in (c.get("remark", "") or "").lower()
            or s in (c.get("alias", "") or "").lower()
            or s in (c.get("wxid", "") or "").lower()
        ]
        chatrooms = [
            r for r in chatrooms
            if s in (r.get("name", "") or "").lower()
            or s in (r.get("room_id", "") or "").lower()
        ]

    return {
        "contacts": contacts,
        "chatrooms": chatrooms,
        "total_contacts": len(contacts),
        "total_chatrooms": len(chatrooms),
        "ready": ready,
        "error": error,
        "hint": hint,
    }


@router.get("/keys/capture")
async def key_capture_status():
    """Return the macOS LLDB key-capture progress."""
    return _capture_snapshot()


@router.post("/keys/capture")
async def start_key_capture():
    """Start the macOS LLDB key capture in the background."""
    platform = Platform.get()
    if not platform.is_macos:
        raise HTTPException(400, "仅 macOS 支持该密钥捕获流程")
    from app.core.macos_key_capture import find_db_storage

    if find_db_storage() is None:
        raise HTTPException(400, "未找到微信数据库目录，请先登录微信")

    with _capture_lock:
        if _capture_state["running"]:
            return _capture_snapshot()
        stop_event = threading.Event()
        _capture_state.update({
            "running": True,
            "started_at": time.time(),
            "finished_at": 0.0,
            "log": [],
            "keys": 0,
            "error": "",
            "db_storage": "",
            "debug_app": "",
            "stop": stop_event,
        })

    loop = asyncio.get_running_loop()

    def worker() -> None:
        try:
            from app.core.macos_key_capture import capture_keys
            from app.utils.paths import get_data_dir

            result = capture_keys(
                stop_event=stop_event,
                log=_append_capture_log,
                destination=get_data_dir() / "all_keys.json",
            )
            with _capture_lock:
                _capture_state["keys"] = len(result.keys)
                _capture_state["error"] = result.error
                _capture_state["db_storage"] = result.db_storage
                _capture_state["debug_app"] = result.debug_app
            if result.keys:
                _append_capture_log("正在用新密钥重新启动自动回复流水线...")
                try:
                    from app.main import reconfigure_auto_reply_pipeline

                    future = asyncio.run_coroutine_threadsafe(
                        reconfigure_auto_reply_pipeline(), loop
                    )
                    state = future.result(timeout=60)
                    _append_capture_log(
                        "自动回复流水线已启动" if state.get("running")
                        else f"自动回复未启动: {state.get('reason', '')}"
                    )
                except Exception as exc:
                    _append_capture_log(f"重启自动回复流水线失败: {exc}")
        except Exception as exc:
            with _capture_lock:
                _capture_state["error"] = str(exc)
            _append_capture_log(f"密钥捕获异常: {exc}")
        finally:
            with _capture_lock:
                _capture_state["running"] = False
                _capture_state["finished_at"] = time.time()
                _capture_state["stop"] = None

    threading.Thread(
        target=worker, daemon=True, name="wechat-key-capture"
    ).start()
    return _capture_snapshot()


@router.post("/keys/capture/stop")
async def stop_key_capture():
    """Ask a running key capture to stop and save what was captured."""
    with _capture_lock:
        stop_event = _capture_state.get("stop")
        running = _capture_state["running"]
    if stop_event is not None:
        stop_event.set()
    return {"running": running, "stopping": stop_event is not None}


@router.get("/status")
async def platform_status():
    """获取平台状态：微信进程、数据库、密钥提取。"""
    platform = Platform.get()
    import json

    wechat_running = await platform.sender.is_wechat_running()
    key_ready = (get_data_dir() / "all_keys.json").exists()
    from pathlib import Path

    capture_available = (
        platform.is_macos
        and Path("/Applications/WeChat.app").is_dir()
        and Path("/usr/bin/lldb").exists()
    )
    wechat_version = ""
    if platform.is_macos:
        extractor = platform.key_extractor
        if hasattr(extractor, "_wechat_version"):
            wechat_version = extractor._wechat_version()
    with _capture_lock:
        capture_running = _capture_state["running"]

    return {
        "platform": platform.name,
        "wechat_running": wechat_running,
        "key_ready": key_ready,
        "db_ready": False,  # 需要实际尝试打开才能确认
        "wechat_version": wechat_version,
        "key_capture_available": capture_available,
        "key_capture_running": capture_running,
    }
