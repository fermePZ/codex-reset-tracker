"""Versioned JSON on an isolated branch. Never check out or execute its contents."""
import json
import os
import subprocess
import time
from pathlib import Path

from tracker import empty_state

BRANCH = "refs/heads/tracker-state"


def encode(state):
    return json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def decode(data):
    state = json.loads(data)
    if state.get("version") != 1 or not all(isinstance(state[k], dict) for k in ("seen", "events")):
        raise ValueError("Invalid state")
    return state


class FileStore:
    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        return decode(self.path.read_text(encoding="utf-8")) if self.path.exists() else empty_state()

    def save(self, state):
        temp = self.path.with_suffix(".tmp")
        temp.write_text(encode(state), encoding="utf-8")
        temp.replace(self.path)


def git(*args, data=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("TELEGRAM_")}
    return subprocess.run(
        ["git", "-c", "user.name=github-actions[bot]", "-c",
         "user.email=41898282+github-actions[bot]@users.noreply.github.com", *args],
        input=data.encode("utf-8") if data is not None else None,
        capture_output=True, check=True, timeout=35, env=env,
    ).stdout.decode("utf-8")


class BranchStore:
    def load(self):
        self.head = None
        self.last = None
        if not git("ls-remote", "--heads", "origin", BRANCH).strip():
            return empty_state()
        git("fetch", "--no-tags", "--depth=1", "origin", BRANCH)
        self.head = git("rev-parse", "FETCH_HEAD").strip()
        self.last = git("show", self.head + ":state.json")
        return decode(self.last)

    def save(self, state):
        content = encode(state)
        if content == self.last:
            return
        blob = git("hash-object", "-w", "--stdin", data=content).strip()
        tree = git("mktree", data=f"100644 blob {blob}\tstate.json\n").strip()
        parents = ["-p", self.head] if self.head else []
        head = git("commit-tree", tree, *parents, "-m", "Update reset tracker state").strip()
        for attempt in range(3):
            try:
                git("push", "origin", f"{head}:{BRANCH}")
                break
            except (subprocess.SubprocessError, OSError):
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)
        self.last, self.head = content, head
