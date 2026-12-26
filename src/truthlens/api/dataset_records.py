"""Incremental parsing using the local API row validation rules."""

import csv
import hashlib
import io
import json
import os
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing, contextmanager

from truthlens.engine.schema import SCORE_FIELDS, validate_record


DEFAULT_RECORD_CHARACTERS = 1024 * 1024


class UploadTooLarge(ValueError):
    pass


class RecordLines:
    """Limit all physical lines consumed by one logical CSV or JSONL record."""

    def __init__(self, stream, limit):
        self.stream = stream
        self.limit = limit
        self.remaining = limit

    def __iter__(self):
        return self

    def __next__(self):
        line = self.stream.readline(self.remaining + 1)
        if not line:
            raise StopIteration
        if len(line) > self.remaining:
            raise ValueError("dataset record exceeds the configured parser character limit")
        self.remaining -= len(line)
        return line

    def reset(self):
        self.remaining = self.limit


def _reject_constant(value):
    raise ValueError(f"invalid number {value}")


def iter_records(stream, fmt, mapping, max_records, max_text, columns, *, record_limit=None, record_id=None):
    lines = RecordLines(stream, record_limit) if record_limit is not None else stream
    csv_id_field = mapping.get("record_id", "record_id") if record_id is not None and fmt == "csv" else None
    if fmt == "csv":
        reader = csv.DictReader(lines, strict=True)
        fields = reader.fieldnames
        if not fields or len(fields) != len(set(fields)):
            raise ValueError("CSV requires unique header columns")
        columns.update(dict.fromkeys(fields))
        raw_rows = reader
    else:
        raw_rows = lines

    count = 0
    # DictReader skips empty CSV rows internally. Those lines also count toward
    # the parser guard until the next record (or EOF).
    while True:
        if record_limit is not None:
            lines.reset()
        raw = next(raw_rows, None)
        if raw is None:
            break
        if count >= max_records:
            raise OverflowError("record limit exceeded")
        count += 1
        if fmt == "csv":
            row_number = count + 1
            if None in raw:
                raise ValueError(f"malformed CSV at row {row_number}: extra fields")
            if csv_id_field is not None and raw.get(csv_id_field) != record_id:
                continue
            item = _map_record(raw, columns, mapping)
        else:
            row_number = count
            if not raw.strip():
                raise ValueError(f"blank JSONL line {row_number}")
            try:
                raw = json.loads(raw, parse_constant=_reject_constant)
            except (ValueError, RecursionError) as exc:
                raise ValueError(f"malformed JSONL at line {row_number}") from exc
            if not isinstance(raw, dict):
                raise ValueError(f"JSONL line {row_number} must be an object")
            item = _map_record(raw, raw, mapping, jsonl=True)
            columns.update(dict.fromkeys(raw))
        try:
            validate_record(item, max_text)
        except ValueError as exc:
            raise ValueError(f"invalid record at row {row_number}: {exc}") from exc
        yield item
    if not count:
        raise ValueError("dataset must contain at least one record")


class HashingReader(io.RawIOBase):
    def __init__(self, source, max_bytes):
        self.source = source
        self.max_bytes = max_bytes
        self.size = 0
        self.digest = hashlib.sha256()

    def readable(self):
        return True

    def readinto(self, buffer):
        count = self.source.readinto(buffer)
        self.size += count
        if self.size > self.max_bytes:
            raise UploadTooLarge("Upload exceeds configured size limit")
        self.digest.update(memoryview(buffer)[:count])
        return count


@contextmanager
def open_records(path, mapping, config, *, expected_sha=None, record_id=None):
    fmt = path.suffix.lstrip(".")
    columns = {}
    with path.open("rb", buffering=0) as source:
        reader = HashingReader(source, config["max_upload_bytes"])
        with io.TextIOWrapper(
            io.BufferedReader(reader, buffer_size=65536),
            encoding="utf-8-sig" if fmt == "csv" else "utf-8",
            newline="" if fmt == "csv" else None,
        ) as stream:
            yield (
                iter_records(
                    stream,
                    fmt,
                    mapping,
                    config["max_records"],
                    config["max_text_characters"],
                    columns,
                    record_limit=config["streaming_max_record_characters"],
                    record_id=record_id,
                ),
                columns,
            )
            if expected_sha is not None and reader.digest.hexdigest() != expected_sha:
                raise ValueError("stored dataset checksum mismatch")


def stage_upload(upload, source, mapping, config):
    digest = hashlib.sha256()
    size = 0
    with source.open("xb") as output:
        while part := upload.read(65536):
            size += len(part)
            if size > config["max_upload_bytes"]:
                raise UploadTooLarge("Upload exceeds configured size limit")
            output.write(part)
            digest.update(part)
        output.flush()
        os.fsync(output.fileno())
    if not size:
        return size, digest.hexdigest(), 0, {}
    checksum = digest.hexdigest()
    count, metadata = scan_upload(source, mapping, config, checksum)
    return size, checksum, count, metadata


def scan_upload(source, mapping, config, checksum):
    count = 0
    present = Counter()
    observed = defaultdict(set)
    score_fields = set()
    score_keys = Counter()
    text_available = True
    aliases = defaultdict(list)
    for target, column in sorted(mapping.items()):
        aliases[column].append(target)
    scratch = source.with_suffix(".ids.sqlite")
    try:
        with (
            closing(sqlite3.connect(scratch)) as ids,
            open_records(source, mapping, config, expected_sha=checksum) as (records, columns),
        ):
            ids.execute("PRAGMA cache_size = -2048")
            ids.execute("CREATE TABLE ids (id TEXT PRIMARY KEY) WITHOUT ROWID")
            batch = []
            for record in records:
                batch.append((record["record_id"],))
                if len(batch) >= config["streaming_batch_size"]:
                    ids.executemany("INSERT INTO ids VALUES (?)", batch)
                    batch.clear()
                count += 1
                scores = record.get("scores") or {}
                score_fields.update(scores)
                score_keys.update(scores.keys())
                text_available &= isinstance(record.get("text"), str)
                for key in record.keys() | aliases.keys() | scores.keys():
                    if key in SCORE_FIELDS:
                        value = scores.get(key)
                    else:
                        value = next(
                            (
                                record[target]
                                for target in aliases.get(key, (key,))
                                if record.get(target) is not None
                            ),
                            None,
                        )
                    if value is not None:
                        present[key] += 1
                        observed[key].add(type(value).__name__)
            ids.executemany("INSERT INTO ids VALUES (?)", batch)
    except sqlite3.IntegrityError as exc:
        raise ValueError("duplicate record identifiers") from exc
    finally:
        scratch.unlink(missing_ok=True)
    fields = list(columns) if source.suffix == ".csv" else sorted(columns)
    schema_fields = fields + sorted(score_fields.difference(fields))
    missing = {key: count - present[key] for key in schema_fields}
    return count, {
        "statistics_version": 1,
        "columns": fields,
        "observed_types": {key: sorted(observed[key]) for key in schema_fields},
        "missing_counts": missing,
        "available_evidence": sorted(key for key in score_fields if not missing[key]),
        "text_available": text_available,
        "record_id_available": True,
        "streaming_exact_fields": sorted(
            key for key, total in score_keys.items() if total == count
        ),
    }


def _map_record(raw, columns, mapping, jsonl=False):
    # Mapping keys name canonical fields and values name supplied source columns.
    allowed_target = {
        "record_id",
        "text",
        "previous_label",
        "previous_label_guideline_id",
        "previous_label_guideline_version",
        "source_split",
        "source_dataset_id",
        "source_dataset_revision",
    }
    if set(mapping) - allowed_target:
        raise ValueError("unsupported field mapping")
    if jsonl and "scores" in raw:
        mapped = dict(raw)
        for target, source in mapping.items():
            if source in raw:
                mapped[target] = raw[source]
                if source != target:
                    mapped.pop(source, None)
        return mapped
    source_for = {target: mapping.get(target, target) for target in allowed_target}
    known = set(source_for.values()) | set(SCORE_FIELDS)
    unknown = set(columns) - known
    if unknown:
        raise ValueError(f"unsupported columns: {sorted(unknown)}")
    item = {
        target: raw[source]
        for target, source in source_for.items()
        if source in raw and raw[source] not in (None, "")
    }
    if "record_id" not in item:
        raise ValueError("record_id is required; explicitly map a source identifier column")
    if "text" in item and not isinstance(item["text"], str):
        raise ValueError("text must be a string")
    if "previous_label" in item:
        value = item["previous_label"]
        if isinstance(value, str):
            if value not in {"0", "1"}:
                raise ValueError("previous_label must be 0 or 1")
            item["previous_label"] = int(value)
        elif value not in (0, 1) or isinstance(value, bool):
            raise ValueError("previous_label must be 0 or 1")
    scores = {}
    for name in SCORE_FIELDS:
        value = raw.get(name)
        if value not in (None, ""):
            if isinstance(value, str):
                try:
                    value = float(value)
                except ValueError as exc:
                    raise ValueError(f"score {name} must be numeric") from exc
            scores[name] = value
    if scores:
        item["scores"] = scores
    return item
