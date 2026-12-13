"""Claude Code hooks that maintain log.txt in the AGENTS.md format.

Usage (called by .claude/settings.json):
    python log_hook.py session-start      # SessionStart
    python log_hook.py prompt             # UserPromptSubmit
    python log_hook.py stop               # Stop

The hook payload arrives as JSON on stdin. The script never prints to stdout
except for the Stop hook's block decision, so it does not add context to the
conversation.
"""

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_DIR = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
LOG_PATH = PROJECT_DIR / "log.txt"
STATE_DIR = PROJECT_DIR / ".claude" / "hooks" / ".state"
TOOL_NAME = "Claude Code"

SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),                 # OpenAI / Anthropic style keys
    re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,})"),           # GitHub tokens
    re.compile(r"AKIA[0-9A-Z]{16}"),                        # AWS access key IDs
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),                 # Google API keys
    re.compile(r"xox[abprs]-[A-Za-z0-9\-]{10,}"),           # Slack tokens
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(api[_-]?key|secret|token|password|passwd)\b(\s*[:=]\s*)(\S+)"),
]
EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def redact(text: str) -> str:
    for pattern in SECRET_PATTERNS:
        if pattern.groups == 3:
            text = pattern.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", text)
        else:
            text = pattern.sub("[REDACTED]", text)
    return EMAIL_PATTERN.sub("[REDACTED EMAIL]", text)


def append(text: str) -> int:
    """Append text to log.txt (UTF-8, LF). Returns the byte offset where it starts."""
    LOG_PATH.touch(exist_ok=True)
    start = LOG_PATH.stat().st_size
    prefix = "\n" if start > 0 else ""
    with open(LOG_PATH, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(prefix + text)
    return start


def git(*args: str) -> str:
    try:
        out = subprocess.run(["git", "-C", str(PROJECT_DIR), *args],
                             capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        return ""


def state_file(session_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_\-]", "_", session_id or "unknown")
    return STATE_DIR / f"{safe}.json"


def model_of(payload: dict) -> str:
    model = payload.get("model")
    if isinstance(model, dict):
        model = model.get("id") or model.get("display_name")
    return model or ""


def session_start(payload: dict) -> None:
    source = payload.get("source", "startup")
    branch = git("rev-parse", "--abbrev-ref", "HEAD") or "unavailable"
    toplevel = git("rev-parse", "--show-toplevel") or str(PROJECT_DIR)
    common = git("rev-parse", "--git-common-dir")
    worktree = "main" if common in ("", ".git") else toplevel
    model = model_of(payload)

    lines = [f"## [{now_iso()}] SESSION START", "", f"tool={TOOL_NAME}"]
    lines.append(f"model={model}" if model else "Note: model identifier not provided in hook metadata.")
    lines += [
        f"Repo Root: {toplevel}",
        f"Branch: {branch}",
        f"Worktree: {worktree}",
        "Parent Agent: none",
        f"Session ID: {payload.get('session_id', 'unavailable')}",
    ]
    if source != "startup":
        lines.append(f"Note: session {source} (not a fresh start).")
    append("\n".join(lines) + "\n")

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    state_file(payload.get("session_id", "")).with_suffix(".model").write_text(model, encoding="utf-8")


def prompt(payload: dict) -> None:
    text = redact(payload.get("prompt", "")).strip()
    first_line = next((l.strip() for l in text.splitlines() if l.strip()), "Untitled turn")
    title = first_line if len(first_line) <= 70 else first_line[:67] + "..."
    start = append(f"## [{now_iso()}] {title}\n\nUser Prompt:\n{text}\n")

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    state_file(payload.get("session_id", "")).write_text(json.dumps({"offset": start}), encoding="utf-8")


def stop(payload: dict) -> None:
    sf = state_file(payload.get("session_id", ""))
    if not sf.exists():
        return
    if payload.get("stop_hook_active"):
        sf.unlink(missing_ok=True)  # already asked once this turn; never loop
        return

    offset = json.loads(sf.read_text(encoding="utf-8")).get("offset", 0)
    with open(LOG_PATH, "rb") as fh:
        fh.seek(offset)
        entry = fh.read().decode("utf-8", errors="replace")

    if all(label in entry for label in ("Agent Response Summary:", "Actions:", "Context:")):
        sf.unlink(missing_ok=True)
        return

    model_file = sf.with_suffix(".model")
    model = model_file.read_text(encoding="utf-8").strip() if model_file.exists() else ""
    model_line = f"model={model}" if model else "model=<your runtime model id>"
    reason = (
        "Before finishing, append this turn's remaining sections to the END of log.txt "
        "(the heading and User Prompt are already written; do not edit earlier lines). "
        "Use UTF-8, LF line endings, and exactly this layout:\n\n"
        "Agent Response Summary:\n<what you did and decided>\n\n"
        "Actions:\n- <tool calls, file changes, outcomes, corrections>\n\n"
        f"Context:\ntool={TOOL_NAME}\n{model_line}\n<branch, files, open questions>\n\n"
        "Keep secrets and personal data out. Label any summaries or omissions."
    )
    print(json.dumps({"decision": "block", "reason": reason}))


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        raw = sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        payload = {}
    try:
        {"session-start": session_start, "prompt": prompt, "stop": stop}[mode](payload)
    except KeyError:
        print(f"unknown mode: {mode}", file=sys.stderr)
    except Exception as exc:  # never break the session because of logging
        print(f"log_hook error: {exc}", file=sys.stderr)


if __name__ == "__main__":
    main()
