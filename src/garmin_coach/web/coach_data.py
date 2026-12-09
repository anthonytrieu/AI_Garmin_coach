"""Bounded, read-only views of owner data. No credentials or arbitrary files."""

from __future__ import annotations

import json
import re
from contextvars import ContextVar
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import settings, store, tracking

Kind = Literal[
    "all", "workout", "template", "meal", "weight", "ride", "schedule",
    "food-day", "rotation", "note",
]
Short = Annotated[str, Field(max_length=120)]
Offset = Annotated[int, Field(ge=0, le=1000000)]
Day = Annotated[str, Field(pattern=r"^$|^\d{4}-\d{2}-\d{2}$", max_length=10)]


class DeviceContext(BaseModel):
    """Only explicitly selected device-side training data, never raw localStorage."""

    model_config = ConfigDict(extra="forbid")
    local_date: date | None = None
    fuel_plans: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    cycling_schedule: dict[str, str] = Field(default_factory=dict, max_length=500)
    workout_draft: dict[str, Any] | None = None
    unavailable: list[str] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def bounded(self) -> DeviceContext:
        if len(self.model_dump_json()) > 100000:
            raise ValueError("Device training context too large")
        return self


device_context: ContextVar[DeviceContext | None] = ContextVar("coach_device", default=None)


def _normal(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold().replace("_", " ")))


def _records() -> list[dict[str, Any]]:
    return [r for r in tracking.read_all()["records"] if r["data"] is not None]


def _preview(value: Any, path: str = "") -> Any:
    """Keep exact values; explicitly identify every excerpt and its retrieval path."""
    if isinstance(value, str) and len(value) > 300:
        return {"excerpt": value[:300], "characters": len(value), "read_path": path}
    if isinstance(value, list):
        # Packed sets retain every measurement and flag without repetitive field names.
        if path.endswith("/sets") and all(isinstance(v, dict) for v in value):
            columns = ["weight", "reps", "done", "edited", "warmup", "rir"]
            return {
                "columns": columns,
                "rows": [[s.get(k) for k in columns] for s in value[:10]],
                "total": len(value), "next_offset": 10 if len(value) > 10 else None,
                "read_path": path,
            }
        items = [_preview(v, f"{path}/{i}") for i, v in enumerate(value[:10])]
        if len(value) <= 10:
            return items
        return {"items": items, "total": len(value), "next_offset": 10, "read_path": path}
    if isinstance(value, dict):
        return {k: _preview(v, f"{path}/{k}") for k, v in value.items()}
    return value


def _page(value: Any, path: str, offset: int) -> dict[str, Any]:
    # Paths select JSON fields only; they never name files, URLs or database tables.
    try:
        for key in path.strip("/").split("/") if path else []:
            value = value[int(key)] if isinstance(value, list) else value[key]
    except (KeyError, IndexError, TypeError, ValueError):
        return {"error": "Unknown data path"}
    if isinstance(value, str):
        end = min(offset + 3500, len(value))
        while len(json.dumps(value[offset:end])) > 4000:
            end = offset + max(1, (end - offset) // 2)
        return {"text": value[offset:end], "characters": len(value),
                "next_offset": end if end < len(value) else None, "path": path}
    if isinstance(value, list):
        # Fit each page to the tool budget, including unusually large exercises.
        items: list[Any] = []
        for i in range(offset, min(offset + 5, len(value))):
            item = _preview(value[i], f"{path}/{i}")
            if len(json.dumps(items + [item])) > 4500:
                if not items:
                    item = {"read_path": f"{path}/{i}", "fields": list(value[i])}
                else:
                    break
            items.append(item)
        end = offset + len(items)
        return {"items": items, "total": len(value), "offset": offset,
                "next_offset": end if end < len(value) else None, "path": path}
    preview = _preview(value, path)
    if len(json.dumps(preview)) > 4500 and isinstance(value, dict):
        preview = {
            k: {"read_path": f"{path}/{k}", "total": len(v)}
            if isinstance(v, (list, dict)) else _preview(v, f"{path}/{k}")
            for k, v in value.items()
        }
        if len(json.dumps(preview)) > 4500:
            keys = list(value)[offset:offset + 10]
            end = offset + len(keys)
            return {"data": {k: _preview(value[k], f"{path}/{k}") for k in keys},
                    "total_fields": len(value), "path": path,
                    "next_offset": end if end < len(value) else None}
    return {"data": preview, "path": path}


def search_app_records(
    kind: Kind = "all", query: Short = "", start_date: Day = "", end_date: Day = "",
    offset: Offset = 0, limit: int = 5,
) -> dict[str, Any]:
    """Search saved app logs by inclusive dates and workout/template/exercise name. Not Garmin."""
    for day in (start_date, end_date):
        if day:
            date.fromisoformat(day)
    if start_date and end_date and start_date > end_date:
        return {"error": "start_date must precede end_date"}
    records = _records()
    templates = {r["id"]: r["data"].get("name", "")
                 for r in records if r["kind"] == "template"}
    matches = []
    for record in records:
        data = record["data"]
        day = data.get("date", "")
        if kind != "all" and record["kind"] != kind:
            continue
        if (start_date and day < start_date) or (end_date and (not day or day > end_date)):
            continue
        template = templates.get(data.get("templateId"), "")
        searchable = _normal(json.dumps(data, ensure_ascii=False) + " " + template)
        if query and not all(word in searchable.split() for word in _normal(query).split()):
            continue
        summary = {k: v for k, v in data.items() if k != "exercises"}
        if "exercises" in data:
            summary["exercise_names"] = [e["name"] for e in data["exercises"]]
            summary["exercise_count"] = len(data["exercises"])
            summary["completed_sets"] = sum(s.get("done", False)
                                            for e in data["exercises"] for s in e["sets"])
        match = {**{k: v for k, v in record.items() if k != "data"},
                 "template_name": template, "data": _preview(summary)}
        if len(json.dumps(match)) > 4000:
            match["data"] = {k: v for k, v in summary.items() if k in {
                "date", "name", "status", "exercise_count", "completed_sets",
            }}
            match["details"] = "Use read_app_record for full contents"
        matches.append(match)
    matches.sort(key=lambda r: (r["data"].get("date", ""), r["updated"], r["id"]), reverse=True)
    selected: list[dict[str, Any]] = []
    for item in matches[offset:offset + limit]:
        if selected and len(json.dumps(selected + [item])) > 4500:
            break
        selected.append(item)
    end = offset + len(selected)
    return {"source": "saved app records", "total": len(matches), "offset": offset,
            "records": selected, "next_offset": end if end < len(matches) else None}


def read_app_record(
    kind: Kind, record_id: Short, path: Short = "", offset: Offset = 0,
) -> dict[str, Any]:
    """Read exact saved fields, sets and notes. Follow read_path/next_offset for excerpts/pages."""
    record = next((r for r in _records() if r["kind"] == kind and r["id"] == record_id), None)
    if record is None:
        return {"error": "Saved app record not found"}
    return {"source": "saved app record", "kind": kind, "id": record_id,
            "revision": record["revision"], "updated": record["updated"],
            **_page(record["data"], path, offset)}


def read_coach_context(
    section: Literal["profile", "training_plan", "cycling_sessions"], offset: Offset = 0,
) -> dict[str, Any]:
    """Read configured athlete profile, current training plan or cycling session definitions."""
    plan = settings.current_plan() if section == "training_plan" else None
    value = (settings.athlete_context(None) if section == "profile" else
             (plan[1] if plan else "No plan configured.") if section == "training_plan" else
             settings.session_plan() or "No cycling sessions configured.")
    return {"source": "configured " + section, **_page(value, "", offset)}


def read_device_training(
    section: Literal["fuel_plans", "cycling_schedule", "workout_draft"],
    path: Short = "", offset: Offset = 0,
) -> dict[str, Any]:
    """Read this device's saved fueling plans, cycling dates or unsynced draft, not actuals."""
    context = device_context.get()
    if context is None or section in context.unavailable:
        return {"error": "Device data unavailable; no conclusion about whether it exists"}
    value = getattr(context, section)
    return {"source": "current device only; not server-saved or completed evidence",
            **_page(value, path, offset)}


def search_coach_history(query: Short, offset: Offset = 0, limit: int = 5) -> dict[str, Any]:
    """Find prior chat messages. Assistant statements are not evidence of completed training."""
    matches = []
    for summary in store.list_conversations():
        conversation = store.get_conversation(summary["id"])
        if conversation is None:
            continue
        for index, message in enumerate(conversation["messages"]):
            if _normal(query) in _normal(message["text"]):
                matches.append({"conversation_id": summary["id"], "message_index": index,
                                "role": message["role"], "created_at": message["created_at"],
                                "text": _preview(message["text"])})
    end = offset + limit
    return {"source": "chat transcript; user reports and assistant interpretations",
            "total": len(matches), "messages": matches[offset:end],
            "next_offset": end if end < len(matches) else None}


def read_coach_message(
    conversation_id: Short, message_index: Offset, offset: Offset = 0,
) -> dict[str, Any]:
    """Read a previous user or assistant message in full, in bounded text pages."""
    conversation = store.get_conversation(conversation_id)
    if conversation is None or message_index >= len(conversation["messages"]):
        return {"error": "Chat message not found"}
    message = conversation["messages"][message_index]
    return {"source": "chat transcript", "role": message["role"],
            "created_at": message["created_at"], **_page(message["text"], "", offset)}


def summarize_app_data(
    start_date: Day = "", end_date: Day = "", offset: Offset = 0,
) -> dict[str, Any]:
    """App counts, completed training and daily food totals. Inclusive dates; paged daily rows."""
    for day in (start_date, end_date):
        if day:
            date.fromisoformat(day)
    if start_date and end_date and start_date > end_date:
        return {"error": "start_date must precede end_date"}
    snapshot = tracking.read_all()
    inventory: dict[str, dict[str, Any]] = {}
    food: dict[str, dict[str, Any]] = {}
    statuses: dict[str, int] = {}
    minutes = 0.0
    for record in snapshot["records"]:
        data = record["data"]
        if data is None:
            continue
        day = data.get("date", "")
        if (start_date and day < start_date) or (end_date and (not day or day > end_date)):
            continue
        kind = record["kind"]
        entry = inventory.setdefault(kind, {"count": 0, "first_date": None, "last_date": None})
        entry["count"] += 1
        if day:
            entry["first_date"] = min(entry["first_date"] or day, day)
            entry["last_date"] = max(entry["last_date"] or day, day)
        if kind == "workout":
            status = data["status"]
            statuses[status] = statuses.get(status, 0) + 1
        if kind == "ride":
            minutes += data["minutes"]
        if kind in {"meal", "food-day"}:
            daily = food.setdefault(day, {"date": day, "calories": 0, "known_protein_g": 0,
                                          "unknown_protein_meals": 0, "meals": 0,
                                          "marked_complete": False})
            if kind == "food-day":
                daily["marked_complete"] = data["complete"]
            else:
                daily["meals"] += 1
                daily["calories"] += data["calories"] * data["servings"]
                if data["protein"] is None:
                    daily["unknown_protein_meals"] += 1
                else:
                    daily["known_protein_g"] += data["protein"] * data["servings"]
    daily_rows = [food[k] for k in sorted(food, reverse=True)]
    end = offset + 7
    return {"source": "saved app records", "inventory": inventory,
            "rotation_position": snapshot["position"], "workout_status_counts": statuses,
            "manual_ride_minutes": minutes, "food_days": daily_rows[offset:end],
            "food_days_total": len(food), "next_offset": end if end < len(food) else None,
            "coverage": "Totals describe logged food only. Missing days/intake are unknown."}


TOOLS = {fn.__name__: fn for fn in (
    search_app_records, read_app_record, read_coach_context, read_device_training,
    search_coach_history, read_coach_message, summarize_app_data,
)}
