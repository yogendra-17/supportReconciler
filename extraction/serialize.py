"""JSON serialization for the audit artifacts (DispositionRecord, ExtractionAudit).

Recursively turns the dataclass/enum/datetime graph into JSON-able primitives so a
human — or a downstream system — can read the full decision trail. Enums become their
string value, datetimes their ISO-8601 form, dataclasses their field dict.

PII note: everything reachable from a DispositionRecord or ExtractionAudit was
produced downstream of redaction (model output over a redacted body, pseudonymous
`rider_id`, `booking_ref`, amounts, the redacted-body hash). `rider_name` and
`contact` never enter these types, so the serialized trail is PII-free by
construction — not by a scrub step here.
"""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum
from typing import Any


def to_jsonable(obj: Any) -> Any:
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, datetime):
        return obj.isoformat()
    if is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_jsonable(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [to_jsonable(x) for x in obj]
    # Unknown type: fail loud rather than silently stringify something structured.
    raise TypeError(f"to_jsonable: unsupported type {type(obj).__name__}")
