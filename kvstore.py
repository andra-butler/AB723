"""Persistent key-value database using a linear in-memory index."""

import copy
import json
import os
import shlex
import time
from dataclasses import dataclass
from typing import Any, List, Optional, Sequence, Tuple


class CommandError(Exception):
    """An invalid command or operation for the current database state."""


@dataclass
class Entry:
    key: str
    kind: str
    value: Any
    expires_at: Optional[float] = None


class Database:
    """A small database whose journal is replayed to rebuild its index."""

    def __init__(self, path: str = "data.db") -> None:
        self.path = path
        self.entries: List[Entry] = []
        self._transaction_entries: Optional[List[Entry]] = None
        self._pending_events: List[list] = []
        self._replay()
        with open(self.path, "a", encoding="utf-8"):
            pass

    def execute(self, line: str) -> Optional[List[str]]:
        """Execute one CLI line and return output lines, or None for EXIT."""
        try:
            parts = shlex.split(line)
        except ValueError as error:
            raise CommandError("invalid quoting: {}".format(error))
        if not parts:
            return []

        command = parts[0].upper()
        args = parts[1:]
        if command == "EXIT":
            self._require_count(args, 0)
            return None
        if command == "BEGIN":
            self._require_count(args, 0)
            if self._transaction_entries is not None:
                raise CommandError("transaction already active")
            self._transaction_entries = copy.deepcopy(self.entries)
            self._pending_events = []
            return ["OK"]
        if command == "COMMIT":
            self._require_count(args, 0)
            if self._transaction_entries is None:
                raise CommandError("no active transaction")
            self._append_event(["BATCH", self._pending_events])
            self.entries = self._transaction_entries
            self._transaction_entries = None
            self._pending_events = []
            return ["OK"]
        if command == "ABORT":
            self._require_count(args, 0)
            if self._transaction_entries is None:
                raise CommandError("no active transaction")
            self._transaction_entries = None
            self._pending_events = []
            return ["OK"]

        if command == "SET":
            self._require_count(args, 2)
            self._record(["SET", args[0], args[1]])
            return ["OK"]
        if command == "GET":
            self._require_count(args, 1)
            entry = self._find(self._active_entries(), args[0])
            self._ensure_kind(entry, "string", args[0])
            return [entry.value if entry is not None else ""]
        if command == "DEL":
            self._require_count(args, 1)
            existed = self._find(self._active_entries(), args[0]) is not None
            self._record(["DEL", args[0]])
            return ["1" if existed else "0"]
        if command == "EXISTS":
            self._require_count(args, 1)
            return [
                "1"
                if self._find(self._active_entries(), args[0]) is not None
                else "0"
            ]
        if command == "MSET":
            if len(args) < 2 or len(args) % 2:
                raise CommandError("MSET requires key/value pairs")
            pairs = [[args[index], args[index + 1]] for index in range(0, len(args), 2)]
            self._record(["MSET", pairs])
            return ["OK"]
        if command == "MGET":
            if not args:
                raise CommandError("MGET requires at least one key")
            output = []
            for key in args:
                entry = self._find(self._active_entries(), key)
                self._ensure_kind(entry, "string", key)
                output.append(entry.value if entry is not None else "")
            return output
        if command == "EXPIRE":
            self._require_count(args, 2)
            try:
                seconds = int(args[1])
            except ValueError:
                raise CommandError("expiration must be an integer number of seconds")
            entry = self._find(self._active_entries(), args[0])
            if entry is None:
                return ["0"]
            self._record(["EXPIRE", args[0], time.time() + seconds])
            return ["1"]
        if command == "TTL":
            self._require_count(args, 1)
            entry = self._find(self._active_entries(), args[0])
            if entry is None:
                return ["-2"]
            if entry.expires_at is None:
                return ["-1"]
            return [str(max(0, int(entry.expires_at - time.time())))]
        if command == "RANGE":
            self._require_count(args, 2)
            keys = [
                entry.key
                for entry in self._active_entries()
                if self._is_live(entry)
                and (not args[0] or entry.key >= args[0])
                and (not args[1] or entry.key <= args[1])
            ]
            return sorted(keys) + ["END"]
        if command == "HSET":
            self._require_count(args, 3)
            entry = self._find(self._active_entries(), args[0])
            self._ensure_kind(entry, "hash", args[0])
            is_new = entry is None or self._hash_get(entry.value, args[1]) is None
            self._record(["HSET", args[0], args[1], args[2]])
            return ["1" if is_new else "0"]
        if command == "HGET":
            self._require_count(args, 2)
            entry = self._find(self._active_entries(), args[0])
            self._ensure_kind(entry, "hash", args[0])
            value = self._hash_get(entry.value, args[1]) if entry else None
            return [value if value is not None else ""]
        if command == "HGETALL":
            self._require_count(args, 1)
            entry = self._find(self._active_entries(), args[0])
            self._ensure_kind(entry, "hash", args[0])
            if entry is None:
                return []
            return ["{} {}".format(field, value) for field, value in entry.value]
        if command in ("LPUSH", "RPUSH"):
            self._require_count(args, 2)
            entry = self._find(self._active_entries(), args[0])
            self._ensure_kind(entry, "list", args[0])
            self._record([command, args[0], args[1]])
            updated = self._find(self._active_entries(), args[0])
            return [str(len(updated.value))]
        if command == "LRANGE":
            self._require_count(args, 3)
            entry = self._find(self._active_entries(), args[0])
            self._ensure_kind(entry, "list", args[0])
            if entry is None:
                return []
            start = self._parse_index(args[1])
            stop = self._parse_index(args[2])
            return self._slice(entry.value, start, stop)
        if command == "LPOP":
            self._require_count(args, 1)
            entry = self._find(self._active_entries(), args[0])
            self._ensure_kind(entry, "list", args[0])
            if entry is None or not entry.value:
                return [""]
            value = entry.value[0]
            self._record(["LPOP", args[0]])
            return [value]
        if command in ("INCR", "DECR"):
            self._require_count(args, 1)
            entry = self._find(self._active_entries(), args[0])
            self._ensure_kind(entry, "string", args[0])
            try:
                current = int(entry.value) if entry is not None else 0
            except ValueError:
                raise CommandError("value is not an integer")
            updated = current + (1 if command == "INCR" else -1)
            self._record(["SET", args[0], str(updated)])
            return [str(updated)]
        if command == "FLUSHDB":
            self._require_count(args, 0)
            self._record(["FLUSHDB"])
            return ["OK"]
        raise CommandError("unknown command: {}".format(parts[0]))

    def _active_entries(self) -> List[Entry]:
        if self._transaction_entries is not None:
            return self._transaction_entries
        return self.entries

    def _record(self, event: list) -> None:
        if self._transaction_entries is not None:
            self._apply(event, self._transaction_entries)
            self._pending_events.append(event)
            return
        self._append_event(event)
        self._apply(event, self.entries)

    def _append_event(self, event: list) -> None:
        with open(self.path, "a", encoding="utf-8") as journal:
            journal.write(json.dumps(event, separators=(",", ":")) + "\n")
            journal.flush()
            os.fsync(journal.fileno())

    def _replay(self) -> None:
        if not os.path.exists(self.path):
            return
        with open(self.path, "r", encoding="utf-8") as journal:
            lines = journal.readlines()
        for index, line in enumerate(lines):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                if index == len(lines) - 1 and not line.endswith("\n"):
                    break
                raise ValueError("invalid journal record on line {}".format(index + 1))
            self._apply_event(event, self.entries)

    @classmethod
    def _apply_event(cls, event: list, entries: List[Entry]) -> None:
        if not isinstance(event, list) or not event:
            raise ValueError("invalid journal event")
        if event[0] == "BATCH":
            if len(event) != 2 or not isinstance(event[1], list):
                raise ValueError("invalid transaction journal event")
            for nested_event in event[1]:
                cls._apply_event(nested_event, entries)
            return
        cls._apply(event, entries)

    @classmethod
    def _apply(cls, event: list, entries: List[Entry]) -> None:
        operation = event[0]
        if operation == "SET":
            cls._put(entries, Entry(event[1], "string", event[2]))
        elif operation == "MSET":
            for key, value in event[1]:
                cls._put(entries, Entry(key, "string", value))
        elif operation == "DEL":
            cls._remove(entries, event[1])
        elif operation == "EXPIRE":
            entry = cls._find(entries, event[1])
            if entry is not None:
                entry.expires_at = float(event[2])
        elif operation == "HSET":
            entry = cls._find(entries, event[1])
            if entry is None:
                entry = Entry(event[1], "hash", [])
                entries.append(entry)
            field, value = event[2], event[3]
            for index, pair in enumerate(entry.value):
                if pair[0] == field:
                    entry.value[index] = [field, value]
                    break
            else:
                entry.value.append([field, value])
        elif operation in ("LPUSH", "RPUSH"):
            entry = cls._find(entries, event[1])
            if entry is None:
                entry = Entry(event[1], "list", [])
                entries.append(entry)
            if operation == "LPUSH":
                entry.value.insert(0, event[2])
            else:
                entry.value.append(event[2])
        elif operation == "LPOP":
            entry = cls._find(entries, event[1])
            if entry is not None and entry.value:
                entry.value.pop(0)
                if not entry.value:
                    cls._remove(entries, entry.key)
        elif operation == "FLUSHDB":
            entries.clear()
        else:
            raise ValueError("unknown journal operation: {}".format(operation))

    @staticmethod
    def _put(entries: List[Entry], new_entry: Entry) -> None:
        existing = Database._find(entries, new_entry.key)
        if existing is None:
            entries.append(new_entry)
            return
        existing.kind = new_entry.kind
        existing.value = new_entry.value
        existing.expires_at = None

    @staticmethod
    def _remove(entries: List[Entry], key: str) -> None:
        entries[:] = [entry for entry in entries if entry.key != key]

    @staticmethod
    def _find(entries: Sequence[Entry], key: str) -> Optional[Entry]:
        for entry in entries:
            if entry.key == key and Database._is_live(entry):
                return entry
        return None

    @staticmethod
    def _is_live(entry: Entry) -> bool:
        return entry.expires_at is None or entry.expires_at > time.time()

    @staticmethod
    def _hash_get(fields: List[list], field: str) -> Optional[str]:
        for existing_field, value in fields:
            if existing_field == field:
                return value
        return None

    @staticmethod
    def _ensure_kind(
        entry: Optional[Entry], expected: str, key: str
    ) -> None:
        if entry is not None and entry.kind != expected:
            raise CommandError(
                "wrong type for key {!r}: expected {}".format(key, expected)
            )

    @staticmethod
    def _require_count(args: Sequence[str], expected: int) -> None:
        if len(args) != expected:
            raise CommandError("expected {} argument(s), got {}".format(expected, len(args)))

    @staticmethod
    def _parse_index(value: str) -> int:
        try:
            return int(value)
        except ValueError:
            raise CommandError("list index must be an integer")

    @staticmethod
    def _slice(values: List[str], start: int, stop: int) -> List[str]:
        length = len(values)
        if start < 0:
            start = max(0, length + start)
        if stop < 0:
            stop = length + stop
        if start >= length or stop < start:
            return []
        return values[start : min(length, stop + 1)]
