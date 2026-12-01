"""Content addressing.

Everything the engine decides rests on one question: are these two things the
same?  It answers that by hashing, never by asking a file when it was last
written.  A hash is a fact about the bytes; a timestamp is a claim about the
past that the file system is free to get wrong.
"""

from __future__ import annotations

import hashlib
from typing import Iterable, Mapping

CHUNK = 1 << 20

#: The digest of a file that is not there.  Distinct from every real digest so
#: that "missing" can never be confused with "empty" -- an empty file hashes to
#: e3b0c442..., which is a perfectly good digest.
ABSENT = "absent"


def of_bytes(data: bytes) -> str:
    """A digest of some bytes."""
    return hashlib.sha256(data).hexdigest()


def of_file(path: str) -> str:
    """A digest of a file's contents, or :data:`ABSENT` if it is not there."""
    hasher = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            while True:
                chunk = handle.read(CHUNK)
                if not chunk:
                    break
                hasher.update(chunk)
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return ABSENT
    except PermissionError:
        # An unreadable file is not the same as an absent one, but for the
        # purposes of "can I prove this is up to date?" it is just as fatal.
        return ABSENT
    return hasher.hexdigest()


class Builder:
    """A hash built out of labelled, length-prefixed fields.

    Length prefixes matter.  Without them, hashing ``("ab", "c")`` and
    ``("a", "bc")`` gives the same answer, and a build system that thinks two
    different commands are the same command is worse than no build system at
    all.
    """

    def __init__(self, label: str = "tenon/1") -> None:
        self._hash = hashlib.sha256()
        self.field("label", label)

    def field(self, tag: str, value: str) -> "Builder":
        raw = value.encode("utf-8")
        self._hash.update(tag.encode("ascii"))
        self._hash.update(b"\x00")
        self._hash.update(str(len(raw)).encode("ascii"))
        self._hash.update(b"\x00")
        self._hash.update(raw)
        self._hash.update(b"\x00")
        return self

    def mapping(self, tag: str, items: Mapping[str, str]) -> "Builder":
        """A sorted set of name -> digest pairs."""
        self.field(tag, str(len(items)))
        for name in sorted(items):
            self.field("k", name)
            self.field("v", items[name])
        return self

    def sequence(self, tag: str, items: Iterable[str]) -> "Builder":
        """A list, order preserved."""
        values = list(items)
        self.field(tag, str(len(values)))
        for value in values:
            self.field("i", value)
        return self

    def digest(self) -> str:
        return self._hash.hexdigest()


def short(digest: str, width: int = 8) -> str:
    """The first few hex digits, for reports."""
    if digest == ABSENT:
        return ABSENT
    return digest[:width]
