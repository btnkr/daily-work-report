"""汇总目标日期的多工具会话与 Git 证据。"""

from __future__ import annotations

import json
import tempfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from agy_history import collect_agy
from config_settings import expand_path
from cursor_history import collect_cursor
from evidence import allowed_path, day_bounds, deduplicate, event, fingerprint, parse_timestamp, redact_evidence_jwts, within
from git_activity import collect_git, find_repos, git_root
from session_history import collect_claude, collect_codex, collect_qoder, source_dirs

SCHEMA_VERSION = 2



def supplemental_sessions(path: Path, config: dict, start: datetime, end: datetime) -> list[dict]:
    """将 Agent 回查的原文片段接入相同的日期、脱敏和目录过滤流程。"""
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError("Supplement must be a JSON array of source messages")
    sessions = []
    for index, record in enumerate(records, 1):
        if not isinstance(record, dict):
            raise ValueError(f"Supplement record {index} must be an object")
        for field in ("source", "session_id", "timestamp", "text", "source_file"):
            if not isinstance(record.get(field), str) or not record[field].strip():
                raise ValueError(f"Supplement record {index}: {field} must be a non-empty string")
        if record.get("role") not in {"user", "assistant"}:
            raise ValueError(f"Supplement record {index}: role must be user or assistant")
        cwd = record.get("cwd")
        if cwd is not None and (not isinstance(cwd, str) or not cwd.strip()):
            raise ValueError(f"Supplement record {index}: cwd must be a path or null")
        source_file = Path(record["source_file"])
        source_line = record.get("source_line")
        source_key = record.get("source_key")
        if not source_file.is_absolute() or not source_file.is_file():
            raise ValueError(f"Supplement record {index}: source_file must be an existing absolute file")
        if source_line is not None and (type(source_line) is not int or source_line < 1):
            raise ValueError(f"Supplement record {index}: source_line must be a positive integer")
        if source_key is not None and (not isinstance(source_key, str) or not source_key.strip()):
            raise ValueError(f"Supplement record {index}: source_key must be a non-empty string")
        if source_line is None and source_key is None:
            raise ValueError(f"Supplement record {index}: source_line or source_key is required")
        timestamp = parse_timestamp(record["timestamp"])
        if timestamp is None or datetime.fromisoformat(record["timestamp"].replace("Z", "+00:00")).tzinfo is None:
            raise ValueError(f"Supplement record {index}: timestamp must be ISO format with a timezone")
        if not start <= timestamp < end:
            continue
        candidate = event(source_file, source_line, record["timestamp"], record["role"], record["text"], config)
        if candidate is None:
            continue
        if record["session_id"] in config["exclude_session_ids"] or not allowed_path(cwd, config):
            continue
        candidate["cwd"] = cwd
        if source_key is not None:
            candidate["source_key"] = source_key
        sessions.append({"source": record["source"], "id": record["session_id"], "cwd": cwd,
                         "collection_method": "agent", "events": [candidate]})
    return sessions


def build_payload(config: dict, date: str | None, exclude_ids: list[str] | None = None,
                  supplement: str | None = None) -> dict:
    config = dict(config)
    config["exclude_session_ids"] = [*config["exclude_session_ids"], *(exclude_ids or [])]
    start, end = day_bounds(date, config["tz"])
    warnings = []
    agy_roots = source_dirs(config, "agy")
    detected = {
        "codex": any((root / directory).is_dir() for root in source_dirs(config, "codex")
                     for directory in ("sessions", "archived_sessions")),
        "claude": any((root / "projects").is_dir() or (root / "history.jsonl").is_file()
                      for root in source_dirs(config, "claude")),
        "qoder": any((root / directory).is_dir() for root in source_dirs(config, "qoder")
                     for directory in ("projects", "cache/projects", "logs/sessions")),
        "cursor": any(path.is_dir() for path in source_dirs(config, "cursor")),
        "agy": any((root / "history.jsonl").is_file() or (root / "conversations").is_dir()
                   for root in agy_roots),
    }
    for tool, paths in config["sources"].items():
        for path in paths:
            if not path.is_dir():
                warnings.append(f"Configured {tool} data directory not found: {path}")
    sessions = (collect_codex(config, start, end, warnings)
                + collect_claude(config, start, end, warnings)
                + collect_qoder(config, start, end, warnings)
                + collect_agy(agy_roots, config, start, end, warnings))
    sessions += collect_cursor(config, start, end, warnings, event, allowed_path)
    if supplement is not None:
        extra = supplemental_sessions(expand_path(supplement), config, start, end)
        for session in extra:
            detected[session["source"]] = True
        sessions += extra
    unique_sessions = {}
    # 同一会话可能跨项目，按消息的实际目录拆分后再关联仓库。
    for session in sessions:
        for message in session["events"]:
            cwd = message.get("cwd", session["cwd"])
            if not allowed_path(cwd, config):
                continue
            key = (session["source"], session["id"], cwd or "")
            entry = unique_sessions.setdefault(key, {**session, "cwd": cwd, "events": []})
            entry["events"].append(message)
    sessions = [value for _, value in sorted(unique_sessions.items())]
    repos = {str(repo): collect_git(repo, config, start, end, warnings) for repo in find_repos(config, sessions, warnings)}
    streams = defaultdict(list)
    roots = {}
    for session in sessions:
        session["events"] = deduplicate(session["events"], start, end)
        for message in session["events"]:
            message["id"] = fingerprint([session["source"], session["id"], message["role"],
                                          message["at"], message["_text_digest"]])[:20]
            message.pop("_priority", None)
            message.pop("_text_digest", None)
        cwd = session["cwd"]
        if cwd not in roots:
            roots[cwd] = git_root(cwd)
        root = roots[cwd]
        key = str(root) if root else session["cwd"]
        if not root and (not key or expand_path(key) == Path.home()
                         or within(expand_path(key), Path(tempfile.gettempdir()).resolve())):
            key = "__unattached__"
        streams[key].append(session)
    payload = {
        "schema_version": SCHEMA_VERSION, "date": start.date().isoformat(),
        "timezone": config["timezone"], "generated_at": datetime.now(config["tz"]).isoformat(timespec="seconds"),
        "sources": {source: {"detected": available} for source, available in detected.items()},
        "counts": {f"{source}_sessions": len({item["id"] for item in sessions if item["source"] == source})
                   for source in detected},
        "workstreams": [
            {"key": key, "name": config["project_names"].get(key, Path(key).name),
             "sessions": items, "git": repos.get(key)}
            for key, items in sorted(streams.items()) if key != "__unattached__"
        ],
        "git_only": [info for key, info in sorted(repos.items()) if key not in streams and info["commits"]],
        "unattached_sessions": streams.get("__unattached__", []),
        "warnings": sorted(set(warnings)),
    }
    payload["has_evidence"] = bool(sessions or payload["git_only"])
    if not payload["has_evidence"]:
        payload["warnings"].append("No dated evidence available; do not generate a report")
    payload = redact_evidence_jwts(payload)
    stable = json.loads(json.dumps(payload))
    # 日期素材和当前快照分别计算摘要，今天的脏文件不触发历史日报更新。
    stable.pop("generated_at")
    # 没有 agy 素材时沿用已有日报的日期摘要。
    if not stable["counts"]["agy_sessions"]:
        del stable["counts"]["agy_sessions"]
        del stable["sources"]["agy"]
    snapshots = []
    for stream in stable["workstreams"]:
        if stream["git"]:
            snapshot = stream["git"].pop("working_tree")
            snapshot.pop("observed_at")
            snapshots.append({"repo": stream["git"]["repo"], "working_tree": snapshot})
    for info in stable["git_only"]:
        snapshot = info.pop("working_tree")
        snapshot.pop("observed_at")
        snapshots.append({"repo": info["repo"], "working_tree": snapshot})
    payload["evidence_digest"] = fingerprint(stable)
    payload["snapshot_digest"] = fingerprint(sorted(snapshots, key=lambda item: item["repo"]))
    return payload

