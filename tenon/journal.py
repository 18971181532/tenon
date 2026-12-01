"""What the last build knew.

The journal is a claim about the past: "when I finished target T, its command
was this, its inputs hashed to these, and the file I left behind hashed to
that."  A later run compares the world against the claim, and rebuilds when the
claim has stopped being true.

It is written twice, on purpose:

``journal``
    A sorted snapshot.  Canonical, so it diffs cleanly and can be committed.

``journal.log``
    One line per finished target, flushed and fsynced as it happens.  A build
    that is killed halfway leaves this behind, so the work already done is not
    thrown away when the build is started again.

Loading reads the snapshot and then replays the log over it.  Compacting
writes a new snapshot and empties the log; the two files always describe the
same thing, one of them just says it more concisely.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from .errors import JournalError

FORMAT = 1


@dataclass(frozen=True)
class Entry:
    """One target, as of the moment it last finished successfully."""

    target: str
    fingerprint: str
    inputs: dict[str, str] = field(default_factory=dict)
    outputs: dict[str, str] = field(default_factory=dict)
    discovered: tuple[str, ...] = ()
    command: str = ""
    env: dict[str, str] = field(default_factory=dict)

    def to_wire(self) -> dict:
        return {
            "t": self.target,
            "fp": self.fingerprint,
            "cmd": self.command,
            "env": dict(sorted(self.env.items())),
            "in": dict(sorted(self.inputs.items())),
            "out": dict(sorted(self.outputs.items())),
            "dyn": sorted(self.discovered),
        }

    @classmethod
    def from_wire(cls, raw: dict, where: str) -> "Entry":
        try:
            target = str(raw["t"])
            fingerprint = str(raw["fp"])
            inputs = {str(k): str(v) for k, v in (raw.get("in") or {}).items()}
            outputs = {str(k): str(v) for k, v in (raw.get("out") or {}).items()}
            discovered = tuple(sorted(str(x) for x in (raw.get("dyn") or ())))
            command = str(raw.get("cmd") or "")
            env = {str(k): str(v) for k, v in (raw.get("env") or {}).items()}
        except (KeyError, TypeError, AttributeError) as problem:
            raise JournalError(f"{where}: this line is not a journal entry ({problem})") from None
        return cls(target, fingerprint, inputs, outputs, discovered, command, env)


class Journal:
    """The snapshot plus the log, read as one thing."""

    def __init__(self, directory: str) -> None:
        self.directory = directory
        self.snapshot = os.path.join(directory, "journal")
        self.log = os.path.join(directory, "journal.log")
        self.entries: dict[str, Entry] = {}
        self._log_lines = 0

    # -- reading ---------------------------------------------------------

    @classmethod
    def load(cls, directory: str) -> "Journal":
        journal = cls(directory)
        if os.path.exists(journal.snapshot):
            journal._read(journal.snapshot, keep_only_entries=True)
        if os.path.exists(journal.log):
            journal._read(journal.log, keep_only_entries=False)
        return journal

    def _read(self, path: str, keep_only_entries: bool) -> None:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                lines = handle.readlines()
        except OSError as problem:
            raise JournalError(f"cannot read {path}: {problem}") from None

        for number, line in enumerate(lines, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                raw = json.loads(text)
            except ValueError:
                raise JournalError(
                    f"{path}:{number}: not JSON",
                    hint="delete .tenon/ and build again; the journal is a cache",
                ) from None
            if not isinstance(raw, dict):
                raise JournalError(f"{path}:{number}: a journal line has to be an object")
            if "j" in raw:
                if raw["j"] != FORMAT:
                    raise JournalError(
                        f"{path}:{number}: journal format {raw['j']}, this tenon speaks {FORMAT}",
                        hint="delete .tenon/ and build again",
                    )
                continue
            if raw.get("drop"):
                self.entries.pop(str(raw.get("t")), None)
                continue
            entry = Entry.from_wire(raw, f"{path}:{number}")
            self.entries[entry.target] = entry
        if not keep_only_entries:
            self._log_lines = len([x for x in lines if x.strip()])

    def get(self, target: str) -> Entry | None:
        return self.entries.get(target)

    def __contains__(self, target: object) -> bool:
        return target in self.entries

    def __len__(self) -> int:
        return len(self.entries)

    # -- writing ---------------------------------------------------------

    def record(self, entry: Entry) -> None:
        """Remember a finished target, durably, before anything else happens."""
        self.entries[entry.target] = entry
        os.makedirs(self.directory, exist_ok=True)
        line = json.dumps(entry.to_wire(), sort_keys=True, separators=(",", ":"))
        try:
            with open(self.log, "a", encoding="utf-8", newline="\n") as handle:
                handle.write(line + "\n")
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as problem:
            raise JournalError(f"cannot write {self.log}: {problem}") from None
        self._log_lines += 1

    def forget(self, target: str) -> None:
        self.entries.pop(target, None)
        os.makedirs(self.directory, exist_ok=True)
        with open(self.log, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"t": target, "drop": True}, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._log_lines += 1

    def save(self) -> None:
        """Fold the log into a snapshot and empty it."""
        os.makedirs(self.directory, exist_ok=True)
        lines = [json.dumps({"j": FORMAT}, sort_keys=True)]
        for target in sorted(self.entries):
            entry = self.entries[target]
            lines.append(json.dumps(entry.to_wire(), sort_keys=True, separators=(",", ":")))
        text = "\n".join(lines) + "\n"

        temporary = self.snapshot + ".tmp"
        with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self.snapshot)

        if os.path.exists(self.log):
            os.remove(self.log)
        self._log_lines = 0

    def wipe(self) -> None:
        self.entries.clear()
        for path in (self.snapshot, self.log, self.snapshot + ".tmp"):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
        self._log_lines = 0
