"""只读采集 Google Antigravity CLI 保存的文字会话。"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from urllib.parse import urlparse

from cursor_history import local_path
from evidence import allowed_path, event, parse_timestamp, read_jsonl

USER_STEP = 14
ASSISTANT_STEP = 15
COMPLETED_STEP = 3


def varint(data: bytes, offset: int) -> tuple[int, int]:
    value = 0
    for shift in range(0, 64, 7):
        if offset >= len(data):
            break
        byte = data[offset]
        offset += 1
        value |= (byte & 0x7f) << shift
        if byte < 0x80 and (shift < 63 or byte <= 1):
            return value, offset
    raise ValueError("Invalid protobuf varint")


def fields(data: bytes):
    """读取当前会话格式所用的 protobuf 字段，忽略未使用的固定长度字段。"""
    if not isinstance(data, bytes):
        raise ValueError("Expected a protobuf blob")
    offset = 0
    while offset < len(data):
        tag, offset = varint(data, offset)
        number, wire_type = divmod(tag, 8)
        if number == 0:
            raise ValueError("Invalid protobuf field number")
        if wire_type == 0:
            value, offset = varint(data, offset)
            yield number, value
            continue
        if wire_type == 2:
            size, offset = varint(data, offset)
        elif wire_type in (1, 5):
            size = 8 if wire_type == 1 else 4
        else:
            raise ValueError("Unsupported protobuf field type")
        end = offset + size
        if end > len(data):
            raise ValueError("Truncated protobuf field")
        if wire_type == 2:
            yield number, data[offset:end]
        offset = end


def workspace_path(value: str) -> str | None:
    try:
        if value.startswith("file:"):
            return local_path(value) if urlparse(value).path.startswith("/") else None
        windows_path = PureWindowsPath(value)
        if Path(value).is_absolute() or (windows_path.is_absolute() and windows_path.drive.endswith(":")):
            return local_path(value)
    except (OSError, RuntimeError, ValueError):
        return None
    return None


def step_rows(path: Path) -> list[tuple]:
    def read(uri: str) -> list[tuple]:
        with closing(sqlite3.connect(uri, uri=True, timeout=3)) as db:
            return db.execute(
                "SELECT idx, step_type, step_format, metadata, step_payload FROM steps "
                "WHERE step_type IN (?, ?) AND status = ? ORDER BY idx",
                (USER_STEP, ASSISTANT_STEP, COMPLETED_STEP),
            ).fetchall()

    uri = path.resolve().as_uri() + "?mode=ro"
    try:
        return read(uri)
    except sqlite3.OperationalError:
        # 个别 WAL 数据库在只读目录无法创建共享内存文件。仅在无 WAL 时回退。
        wal = path.with_name(path.name + "-wal")
        if wal.exists():
            raise
        rows = read(uri + "&immutable=1")
        if wal.exists():
            return read(uri)
        return rows


def conversation_steps(path: Path, warnings: list[str]):
    try:
        rows = step_rows(path)
    except (OSError, sqlite3.Error) as error:
        warnings.append(f"Cannot read agy conversation {path}: {error}")
        return
    for index, kind, step_format, metadata, payload in rows:
        try:
            if step_format != 0:
                raise ValueError(f"Unsupported step format {step_format}")
            step = dict(fields(payload))
            if step.get(1) != kind:
                raise ValueError("Mismatched conversation step type")
            # UserInput: raw query (2), current context snapshot (12) with workspace URIs (12).
            # PlannerResponse: visible text (1); reasoning and tool calls use other fields.
            if kind == USER_STEP:
                body = list(fields(step.get(19)))
                workspaces = set()
                for field, value in body:
                    if field == 12 and isinstance(value, bytes):
                        for nested_field, nested in fields(value):
                            if nested_field == 12 and isinstance(nested, bytes):
                                cwd = workspace_path(nested.decode("utf-8"))
                                if cwd:
                                    workspaces.add(cwd)
                content = dict(body).get(2, b"")
            else:
                workspaces = set()
                response = dict(fields(step.get(20)))
                if 7 in response:
                    continue
                content = response.get(1, b"")
            if not isinstance(content, bytes):
                raise ValueError("Invalid conversation text field")
            stamp = dict(fields(dict(fields(metadata)).get(1)))
            seconds, nanos = stamp.get(1), stamp.get(2, 0)
            if not isinstance(seconds, int) or not isinstance(nanos, int) or not 0 <= nanos < 10**9:
                raise ValueError("Invalid conversation timestamp")
            at = datetime.fromtimestamp(seconds, timezone.utc).replace(microsecond=nanos // 1000)
            yield index, kind, at, content.decode("utf-8"), workspaces
        except (ValueError, OverflowError, OSError) as error:
            warnings.append(f"Cannot decode agy step {path} (idx={index}): {error}")


def collect_agy(roots: list[Path], config: dict, start: datetime, end: datetime,
                warnings: list[str]) -> list[dict]:
    sessions = []
    excluded = set(config["exclude_session_ids"])
    for root in roots:
        history_path = root / "history.jsonl"
        history = defaultdict(list)
        if history_path.is_file():
            for line, item in read_jsonl(history_path, warnings):
                session_id = item.get("conversationId")
                if isinstance(session_id, str) and session_id and session_id not in excluded:
                    history[session_id].append((line, item))
        databases = {path.stem: path for path in (root / "conversations").glob("*.db") if path.is_file()}
        for session_id in sorted((history.keys() | databases.keys()) - excluded):
            prompts = history.get(session_id, [])
            scopes = {cwd for _, item in prompts if isinstance(item.get("workspace"), str)
                      if (cwd := workspace_path(item["workspace"])) is not None}
            if any(not allowed_path(cwd, config) for cwd in scopes):
                continue
            path = databases.get(session_id)
            messages = []
            turn_scopes = set()
            has_saved_user_text = False
            if path is not None:
                for index, kind, at, text, workspaces in conversation_steps(path, warnings):
                    if kind == USER_STEP:
                        turn_scopes = workspaces
                        scopes.update(workspaces)
                        has_saved_user_text |= bool(text.strip())
                    if not start <= at < end or not text.strip():
                        continue
                    role = "user" if kind == USER_STEP else "assistant"
                    message = event(path, None, at.isoformat(), role, text, config, 1)
                    if message:
                        message["source_key"] = f"steps.idx={index}"
                        message["cwd"] = next(iter(turn_scopes)) if len(turn_scopes) == 1 else None
                        messages.append(message)
            if any(not allowed_path(cwd, config) for cwd in scopes):
                continue
            if not has_saved_user_text:
                # 历史只保留用户输入，用于没有可用会话原文的情况。
                for line, item in prompts:
                    timestamp = item.get("timestamp")
                    at = parse_timestamp(timestamp)
                    text = item.get("display")
                    if item.get("type") is not None or not isinstance(text, str):
                        continue
                    if at is None or not start <= at < end:
                        continue
                    message = event(history_path, line, timestamp, "user", text, config)
                    if message:
                        workspace = item.get("workspace")
                        if isinstance(workspace, str):
                            message["cwd"] = workspace_path(workspace)
                        messages.append(message)
            cwd = next(iter(scopes)) if len(scopes) == 1 else None
            for message in messages:
                message["cwd"] = message.get("cwd") or cwd
            if messages:
                sessions.append({"source": "agy", "id": session_id, "cwd": cwd, "events": messages})
    return sessions
