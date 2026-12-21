from __future__ import annotations

import asyncio
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from vault import ProtectedSession
from typing import Any, Optional


@dataclass
class TgAuthFlow:
    session_name: str
    session_path_base: Path
    api_id: int
    api_hash: str
    phone: str
    phone_code_hash: Optional[str] = None
    stage: str = "new"  # new -> code_sent -> password_needed -> authorized
    started_at: float = 0.0


def _strip_phone(phone: str) -> str:
    # Keep user's format (+...) but remove spaces.
    return (phone or "").strip().replace(" ", "")


def _mask_phone(phone: str) -> str:
    p = _strip_phone(phone)
    digits = [ch for ch in p if ch.isdigit()]
    if len(digits) < 4:
        return "***"
    tail = "".join(digits[-4:])
    return f"+***{tail}"


_SESSION_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def _sanitize_session_name(session_name: str) -> str:
    """
    Keep session names as safe filenames under PROJECT_ROOT.
    """
    s = (session_name or "").strip()
    if not s:
        return ""
    if not _SESSION_RE.fullmatch(s):
        return ""
    return s


def _ensure_thread_event_loop() -> None:
    """
    ThreadingHTTPServer handles requests in worker threads.
    Telethon sync API expects an event loop in the current thread.
    """
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError("event_loop_closed")
    except Exception:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)


def _sent_code_kind(obj: object) -> Optional[str]:
    if obj is None:
        return None
    name = type(obj).__name__
    mapping = {
        "SentCodeTypeApp": "telegram_app",
        "SentCodeTypeSms": "sms",
        "SentCodeTypeCall": "call",
        "SentCodeTypeFlashCall": "flash_call",
        "SentCodeTypeMissedCall": "missed_call",
        "SentCodeTypeEmailCode": "email",
    }
    return mapping.get(name, name)


def _ui_auth_log(event: str, **payload: Any) -> None:
    """
    Best-effort monitor.log events for Telegram UI auth without sensitive data.
    """
    try:
        from .monitor import log_event as _log_event  # type: ignore
    except Exception:
        return

    safe: dict[str, Any] = {}
    blocked = {"phone", "code", "password", "api_hash", "phone_code_hash"}
    for k, v in payload.items():
        if k in blocked:
            continue
        safe[k] = v

    try:
        _log_event(f"TG_AUTH_UI_{event}", **safe)
    except Exception:
        pass


class TgAuthManager:
    """
    Telegram auth helper for first-login flows.

    Security:
    - Never logs phone/code/password/api_hash.
    - Keeps auth flow state only in memory (session file is created by Telethon).
    """

    def __init__(self, project_root: Path, *, flow_ttl_sec: float = 15 * 60) -> None:
        self.project_root = Path(project_root)
        self.flow_ttl_sec = float(flow_ttl_sec)
        self._lock = threading.Lock()
        self._flows: dict[str, TgAuthFlow] = {}

    def _cleanup(self) -> None:
        now = time.time()
        dead: list[str] = []
        for k, f in self._flows.items():
            if f.started_at and (now - f.started_at) > self.flow_ttl_sec:
                dead.append(k)
        for k in dead:
            self._flows.pop(k, None)

    def _session_base_path(self, session_name: str) -> Path:
        return (self.project_root / session_name).resolve()

    def session_info(self, *, session_name: str) -> dict:
        raw = (session_name or "").strip()
        if not raw:
            return {"ok": False, "error": "missing_session_name"}
        name = _sanitize_session_name(raw)
        if not name:
            return {"ok": False, "error": "bad_session_name"}
        base = self._session_base_path(name)
        session_file = Path(str(base) + ".session.vault")
        return {
            "ok": True,
            "session_name": name,
            "session_file": str(session_file),
            "exists": bool(session_file.exists()),
        }

    def start(self, *, session_name: str, api_id: int, api_hash: str, phone: str) -> dict:
        try:
            from telethon.errors import FloodWaitError  # type: ignore
            from telethon.errors.rpcerrorlist import (  # type: ignore
                PhoneNumberBannedError,
                PhoneNumberFloodError,
            )
            from telethon.sync import TelegramClient  # type: ignore
        except Exception:
            return {"ok": False, "error": "telethon_missing"}
        _ensure_thread_event_loop()

        raw_session = (session_name or "").strip()
        if not raw_session:
            return {"ok": False, "error": "missing_session_name"}
        session_name = _sanitize_session_name(raw_session)
        if not session_name:
            return {"ok": False, "error": "bad_session_name"}
        if not api_id or not api_hash:
            return {"ok": False, "error": "missing_api_credentials"}
        phone = _strip_phone(phone)
        if not phone:
            return {"ok": False, "error": "missing_phone"}

        _ui_auth_log("START_REQUEST", session=session_name, phone_masked=_mask_phone(phone))

        with self._lock:
            self._cleanup()
            self._flows.pop(session_name, None)
            flow = TgAuthFlow(
                session_name=session_name,
                session_path_base=self._session_base_path(session_name),
                api_id=int(api_id),
                api_hash=str(api_hash),
                phone=phone,
                started_at=time.time(),
                stage="new",
            )
            self._flows[session_name] = flow

        client = TelegramClient(ProtectedSession(flow.session_path_base.with_suffix(".session.vault")), flow.api_id, flow.api_hash)
        try:
            client.connect()
            if client.is_user_authorized():
                with self._lock:
                    self._flows.pop(session_name, None)
                _ui_auth_log("START_OK", session=session_name, stage="already_authorized")
                return {"ok": True, "stage": "already_authorized"}

            sent = client.send_code_request(flow.phone, force_sms=False)

            phone_code_hash = getattr(sent, "phone_code_hash", None)
            with self._lock:
                f = self._flows.get(session_name)
                if f:
                    f.phone_code_hash = str(phone_code_hash) if phone_code_hash else None
                    f.stage = "code_sent"
                    f.started_at = time.time()

            sent_type = getattr(sent, "type", None)
            next_type = getattr(sent, "next_type", None)
            timeout = getattr(sent, "timeout", None)

            out = {
                "ok": True,
                "stage": "code_sent",
                "session_name": session_name,
                "phone_masked": _mask_phone(phone),
                "delivery": _sent_code_kind(sent_type),
                "next_delivery": _sent_code_kind(next_type),
                "timeout_sec": int(timeout) if isinstance(timeout, (int, float)) else None,
                "resent": False,
            }
            _ui_auth_log(
                "START_OK",
                session=session_name,
                phone_masked=_mask_phone(phone),
                stage="code_sent",
                delivery=out["delivery"],
                next_delivery=out["next_delivery"],
                timeout_sec=out["timeout_sec"],
            )
            return out
        except RuntimeError as e:
            # Telethon may raise "logged in right after sending the code".
            if "logged in right after" in str(e).lower():
                with self._lock:
                    self._flows.pop(session_name, None)
                _ui_auth_log("START_OK", session=session_name, stage="already_authorized")
                return {"ok": True, "stage": "already_authorized"}
            with self._lock:
                self._flows.pop(session_name, None)
            _ui_auth_log("START_ERROR", session=session_name, error="runtime_error", details=str(e)[:200])
            return {"ok": False, "error": "runtime_error"}
        except FloodWaitError as e:
            wait = int(getattr(e, "seconds", 0) or getattr(e, "value", 0) or 0)
            _ui_auth_log("START_ERROR", session=session_name, error="flood_wait", wait_sec=wait)
            return {"ok": False, "error": "flood_wait", "wait_sec": wait}
        except PhoneNumberFloodError:
            _ui_auth_log("START_ERROR", session=session_name, error="phone_number_flood")
            return {"ok": False, "error": "phone_number_flood"}
        except PhoneNumberBannedError:
            _ui_auth_log("START_ERROR", session=session_name, error="phone_number_banned")
            return {"ok": False, "error": "phone_number_banned"}
        except Exception as e:
            # Avoid leaking details; return generic error with class name for debugging.
            with self._lock:
                self._flows.pop(session_name, None)
            _ui_auth_log("START_ERROR", session=session_name, error=type(e).__name__)
            return {"ok": False, "error": type(e).__name__}
        finally:
            try:
                client.disconnect()
            except Exception:
                pass

    def confirm(self, *, session_name: str, code: str) -> dict:
        try:
            from telethon.errors import SessionPasswordNeededError  # type: ignore
            from telethon.errors.rpcerrorlist import (  # type: ignore
                PhoneCodeExpiredError,
                PhoneCodeInvalidError,
            )
            from telethon.sync import TelegramClient  # type: ignore
        except Exception:
            return {"ok": False, "error": "telethon_missing"}
        _ensure_thread_event_loop()

        raw_session = (session_name or "").strip()
        code = (code or "").strip().replace(" ", "")
        if not raw_session:
            return {"ok": False, "error": "missing_session_name"}
        session_name = _sanitize_session_name(raw_session)
        if not session_name:
            return {"ok": False, "error": "bad_session_name"}
        if not code:
            return {"ok": False, "error": "missing_code"}

        _ui_auth_log("CONFIRM_REQUEST", session=session_name)

        with self._lock:
            self._cleanup()
            flow = self._flows.get(session_name)
            if not flow:
                _ui_auth_log("CONFIRM_ERROR", session=session_name, error="no_active_flow")
                return {"ok": False, "error": "no_active_flow"}
            if flow.stage not in {"code_sent", "password_needed"}:
                _ui_auth_log("CONFIRM_ERROR", session=session_name, error="bad_stage", stage=flow.stage)
                return {"ok": False, "error": "bad_stage", "stage": flow.stage}

        client = TelegramClient(ProtectedSession(flow.session_path_base.with_suffix(".session.vault")), flow.api_id, flow.api_hash)
        try:
            client.connect()
            if client.is_user_authorized():
                with self._lock:
                    self._flows.pop(session_name, None)
                _ui_auth_log("CONFIRM_OK", session=session_name, stage="authorized")
                return {"ok": True, "stage": "authorized"}

            try:
                client.sign_in(
                    phone=flow.phone,
                    code=code,
                    phone_code_hash=flow.phone_code_hash,
                )
                with self._lock:
                    self._flows.pop(session_name, None)
                _ui_auth_log("CONFIRM_OK", session=session_name, stage="authorized")
                return {"ok": True, "stage": "authorized"}
            except SessionPasswordNeededError:
                with self._lock:
                    f = self._flows.get(session_name)
                    if f:
                        f.stage = "password_needed"
                _ui_auth_log("CONFIRM_OK", session=session_name, stage="password_needed")
                return {"ok": True, "stage": "password_needed"}
            except PhoneCodeInvalidError:
                _ui_auth_log("CONFIRM_ERROR", session=session_name, error="code_invalid")
                return {"ok": False, "error": "code_invalid"}
            except PhoneCodeExpiredError:
                _ui_auth_log("CONFIRM_ERROR", session=session_name, error="code_expired")
                return {"ok": False, "error": "code_expired"}
        except Exception as e:
            _ui_auth_log("CONFIRM_ERROR", session=session_name, error=type(e).__name__)
            return {"ok": False, "error": type(e).__name__}
        finally:
            try:
                client.disconnect()
            except Exception:
                pass

    def password(self, *, session_name: str, password: str) -> dict:
        try:
            from telethon.errors.rpcerrorlist import PasswordHashInvalidError  # type: ignore
            from telethon.sync import TelegramClient  # type: ignore
        except Exception:
            return {"ok": False, "error": "telethon_missing"}
        _ensure_thread_event_loop()

        raw_session = (session_name or "").strip()
        password = password or ""
        if not raw_session:
            return {"ok": False, "error": "missing_session_name"}
        session_name = _sanitize_session_name(raw_session)
        if not session_name:
            return {"ok": False, "error": "bad_session_name"}
        if not password:
            return {"ok": False, "error": "missing_password"}

        _ui_auth_log("PASSWORD_REQUEST", session=session_name)

        with self._lock:
            self._cleanup()
            flow = self._flows.get(session_name)
            if not flow:
                _ui_auth_log("PASSWORD_ERROR", session=session_name, error="no_active_flow")
                return {"ok": False, "error": "no_active_flow"}
            if flow.stage != "password_needed":
                _ui_auth_log("PASSWORD_ERROR", session=session_name, error="bad_stage", stage=flow.stage)
                return {"ok": False, "error": "bad_stage", "stage": flow.stage}

        client = TelegramClient(ProtectedSession(flow.session_path_base.with_suffix(".session.vault")), flow.api_id, flow.api_hash)
        try:
            client.connect()
            if client.is_user_authorized():
                with self._lock:
                    self._flows.pop(session_name, None)
                _ui_auth_log("PASSWORD_OK", session=session_name, stage="authorized")
                return {"ok": True, "stage": "authorized"}

            try:
                client.sign_in(password=password)
                with self._lock:
                    self._flows.pop(session_name, None)
                _ui_auth_log("PASSWORD_OK", session=session_name, stage="authorized")
                return {"ok": True, "stage": "authorized"}
            except PasswordHashInvalidError:
                _ui_auth_log("PASSWORD_ERROR", session=session_name, error="password_invalid")
                return {"ok": False, "error": "password_invalid"}
        except Exception as e:
            _ui_auth_log("PASSWORD_ERROR", session=session_name, error=type(e).__name__)
            return {"ok": False, "error": type(e).__name__}
        finally:
            try:
                client.disconnect()
            except Exception:
                pass

    def status(self, *, session_name: str) -> dict:
        raw_session = (session_name or "").strip()
        if not raw_session:
            return {"ok": False, "error": "missing_session_name"}
        session_name = _sanitize_session_name(raw_session)
        if not session_name:
            return {"ok": False, "error": "bad_session_name"}
        with self._lock:
            self._cleanup()
            flow = self._flows.get(session_name)
            if not flow:
                return {"ok": True, "active": False}
            return {
                "ok": True,
                "active": True,
                "stage": flow.stage,
                "started_at": flow.started_at,
            }

    def cancel(self, *, session_name: str) -> dict:
        raw_session = (session_name or "").strip()
        if not raw_session:
            return {"ok": False, "error": "missing_session_name"}
        session_name = _sanitize_session_name(raw_session)
        if not session_name:
            return {"ok": False, "error": "bad_session_name"}
        with self._lock:
            self._flows.pop(session_name, None)
        _ui_auth_log("CANCELLED", session=session_name)
        return {"ok": True}
