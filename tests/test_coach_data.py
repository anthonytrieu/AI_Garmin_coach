import asyncio
import copy
import json
from uuid import uuid4

import httpx
import pytest

from garmin_coach.web import chat, coach_data, store, tracking


@pytest.fixture
def saved(monkeypatch, tmp_path):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("GARMIN_COACH_TEMPLATES", raising=False)
    monkeypatch.setenv("GARMIN_COACH_DATA", str(tmp_path))
    monkeypatch.setenv("GARMIN_COACH_PROFILE", str(tmp_path / "profile.md"))
    monkeypatch.setenv("GARMIN_COACH_PLAN_DIR", str(tmp_path / "plans"))
    exercises = [{
        "id": f"curl-{i}", "name": f"Curl variation {i}", "equipment": "Dumbbells",
        "convention": "Per dumbbell", "notes": "Keep form steady",
        "sets": [{"id": f"set-{j}", "weight": 17.5, "reps": 8 if j == 0 else None,
                  "done": j == 0, "warmup": False, "rir": 2} for j in range(2)],
    } for i in range(8)]
    workout = {"name": "Arms", "templateId": "arms-b", "rotationPosition": None,
               "date": "2026-12-08", "status": "completed", "exercises": exercises,
               "notes": "Long source " + "x" * 9900}

    def write(kind, rid, data, revision=0):
        return tracking.write(kind, rid, tracking.Write(
            revision=revision, mutationId=uuid4(), data=data,
        ))

    write("template", "arms-b", {"name": "Arms B", "group": "Arms",
                                 "exercises": exercises})
    write("workout", "arms-dec8", workout)
    write("workout", "deleted", {**workout, "date": "2026-12-07"})
    write("workout", "deleted", None, 1)
    write("meal", "first", {"name": "Breakfast", "date": "2026-12-08", "calories": 200,
                            "protein": 12, "servings": 2})
    write("meal", "second", {"name": "Dinner", "date": "2026-12-08", "calories": 300,
                             "protein": None, "servings": 1})
    write("food-day", "2026-12-08", {"date": "2026-12-08", "complete": False})
    write("food-day", "2026-12-07", {"date": "2026-12-07", "complete": True})
    write("weight", "2026-12-08", {"date": "2026-12-08", "pounds": 175, "note": "AM"})
    write("ride", "bike", {"date": "2026-12-08", "minutes": 40, "note": "Easy"})
    write("schedule", "tomorrow", {"date": "2026-12-09", "name": "Arms B",
                                   "templateId": "arms-b"})
    write("note", "past-note", {"date": "2026-12-08", "text": "Historical owner note"})
    return write, workout


def execute(name, **args):
    return json.loads(asyncio.run(chat.execute_tool(name, json.dumps(args))))


def test_exact_workout_date_template_alias_and_all_sets_without_mutation(saved):
    before = tracking.read_all()
    result = execute("search_app_records", kind="workout", query="Arms B",
                     start_date="2026-12-08", end_date="2026-12-08")
    assert result["total"] == 1
    assert result["records"][0]["id"] == "arms-dec8"
    assert result["records"][0]["data"]["completed_sets"] == 8
    record = execute("read_app_record", kind="workout", record_id="arms-dec8")
    preview = record["data"]["exercises"]
    exercises = preview
    assert len(exercises) == 8
    assert all(e["convention"] == "Per dumbbell" for e in exercises)
    assert exercises[0]["sets"]["rows"][1][:3] == [17.5, None, False]
    text = ""
    offset = 0
    while True:
        part = execute("read_app_record", kind="workout", record_id="arms-dec8",
                       path="/notes", offset=offset)
        text += part["text"]
        if part["next_offset"] is None:
            break
        offset = part["next_offset"]
    assert text == saved[1]["notes"]
    assert "not found" in execute("read_app_record", kind="workout", record_id="deleted")["error"]
    assert tracking.read_all() == before


def test_app_reads_are_fresh_and_summary_respects_portions_and_unknowns(saved):
    write, workout = saved
    result = execute("read_app_record", kind="workout", record_id="arms-dec8")
    assert result["revision"] == 1
    changed = copy.deepcopy(workout)
    changed["name"] = "Updated Arms B"
    write("workout", "arms-dec8", changed, 1)
    assert execute("read_app_record", kind="workout", record_id="arms-dec8")["revision"] == 2
    summary = execute("summarize_app_data", start_date="2026-12-07", end_date="2026-12-08")
    assert summary["workout_status_counts"] == {"completed": 1}
    assert summary["manual_ride_minutes"] == 40
    assert summary["inventory"]["weight"]["count"] == 1
    assert summary["inventory"]["note"]["count"] == 1
    food = summary["food_days"]
    assert food[0]["calories"] == 700 and food[0]["known_protein_g"] == 24
    assert food[0]["unknown_protein_meals"] == 1 and not food[0]["marked_complete"]
    assert food[1]["calories"] == 0 and food[1]["marked_complete"]


def test_unicode_notes_can_be_read_without_exceeding_tool_budget(saved):
    write, workout = saved
    text = "💪訓練" * 2000
    write("workout", "unicode", {**workout, "notes": text})
    result, offset = "", 0
    while True:
        page = execute("read_app_record", kind="workout", record_id="unicode",
                       path="/notes", offset=offset)
        assert "error" not in page and len(json.dumps(page)) < 6000
        result += page["text"]
        if page["next_offset"] is None:
            break
        assert page["next_offset"] > offset
        offset = page["next_offset"]
    assert result == text


def test_bounds_paths_and_credentials_are_not_exposed(saved):
    for name, args in [
        ("search_app_records", {"kind": "tokens"}),
        ("search_app_records", {"start_date": "2026-02-30"}),
        ("search_app_records", {"offset": -1}),
        ("search_app_records", {"limit": 6}),
        ("read_app_record", {"kind": "workout", "record_id": "arms-dec8", "file": "/etc/passwd"}),
        ("read_coach_context", {"section": "garmin_tokens"}),
    ]:
        assert "error" in execute(name, **args)
    assert "Unknown" in execute("read_app_record", kind="workout", record_id="arms-dec8",
                                path="/../../garmin_tokens")["error"]


def test_all_pages_stay_bounded_for_large_exercises_and_sets(saved):
    write, workout = saved
    large = copy.deepcopy(workout)
    large["exercises"] = [copy.deepcopy(large["exercises"][0]) for _ in range(100)]
    for exercise in large["exercises"]:
        exercise["notes"] = "n" * 2000
        exercise["sets"] = [copy.deepcopy(exercise["sets"][0]) for _ in range(100)]
    write("workout", "large", large)
    result = execute("read_app_record", kind="workout", record_id="large")
    assert "error" not in result and len(json.dumps(result)) < 6000
    offset, seen = 0, 0
    while True:
        result = execute("read_app_record", kind="workout", record_id="large",
                         path="/exercises", offset=offset)
        assert "error" not in result and len(json.dumps(result)) < 6000
        seen += len(result["items"])
        if result["next_offset"] is None:
            break
        assert result["next_offset"] > offset
        offset = result["next_offset"]
    assert seen == 100
    result = execute("read_app_record", kind="workout", record_id="large",
                     path="/exercises/0/sets", offset=95)
    assert len(result["items"]) == 5 and result["next_offset"] is None


def test_profile_chat_and_device_reads_are_scoped(saved, tmp_path):
    profile = "Full athlete profile " + "p" * 7000
    (tmp_path / "profile.md").write_text(profile)
    parts = [execute("read_coach_context", section="profile", offset=i)["text"]
             for i in (0, 3500, 7000)]
    assert "".join(parts) == profile
    store.ensure_conversation("past", "Context")
    store.append_message("past", "user", "My elbows felt good in Arms B")
    store.append_message("past", "assistant", "A coaching interpretation")
    found = execute("search_coach_history", query="Arms B")
    assert found["messages"][0]["role"] == "user"
    message = execute("read_coach_message", conversation_id="past", message_index=1)
    assert message["role"] == "assistant"

    async def check():
        assert "unavailable" in json.loads(await chat.execute_tool(
            "read_device_training", '{"section":"fuel_plans"}'))["error"]
        token = coach_data.device_context.set(coach_data.DeviceContext(
            fuel_plans=[{"name": "Long ride", "inputs": {"duration_min": 180}}],
            cycling_schedule={"tempo": "2026-12-09"},
        ))
        try:
            result = json.loads(await chat.execute_tool(
                "read_device_training", '{"section":"fuel_plans"}'))
            assert result["items"][0]["name"] == "Long ride"
        finally:
            coach_data.device_context.reset(token)
        assert "error" in json.loads(await chat.execute_tool(
            "read_device_training", '{"section":"fuel_plans"}'))
    asyncio.run(check())


def test_coach_stream_retrieves_arms_b_from_app_before_answering(saved, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test")
    calls = []

    def respond(request):
        body = json.loads(request.content)
        calls.append(body)
        assert chat._request_size(body["messages"], body["tools"]) <= 28000
        if len(calls) == 1:
            assert "tools are not connected yet" not in body["messages"][0]["content"]
            name, args = "search_app_records", {"kind": "workout", "query": "Arms B",
                                                "start_date": "2026-12-08",
                                                "end_date": "2026-12-08"}
        elif len(calls) == 2:
            assert json.loads(body["messages"][-1]["content"])["records"][0]["id"] == "arms-dec8"
            name, args = "read_app_record", {"kind": "workout", "record_id": "arms-dec8"}
        else:
            result = json.loads(body["messages"][-1]["content"])
            assert len(result["data"]["exercises"]) == 8
            answer = "Your December 8 Arms B has 8 exercises, at 17.5 lb per dumbbell."
            return httpx.Response(200, text="data: " + json.dumps({
                "choices": [{"delta": {"content": answer}}],
            }) + "\n\n")
        delta = {"tool_calls": [{"index": 0, "id": f"t{len(calls)}",
                                 "function": {"name": name, "arguments": json.dumps(args)}}]}
        payload = {"choices": [{"delta": delta}]}
        return httpx.Response(200, text="data: " + json.dumps(payload) + "\n\n")

    real = httpx.AsyncClient
    monkeypatch.setattr(chat.httpx, "AsyncClient", lambda **kw: real(
        transport=httpx.MockTransport(respond), **kw,
    ))

    async def check():
        return [event async for event in chat._events(chat.ChatRequest(
            message="Tell me about my Arms B workout 2026-12-08", session_id="app-test",
        ))]
    before = tracking.read_all()
    events = asyncio.run(check())
    assert any("17.5 lb per dumbbell" in e for e in events)
    assert len(calls) == 3
    assert tracking.read_all() == before
    assert all("Recent activities" not in e for e in events)


def test_garmin_tools_load_on_demand_and_still_read_rides(saved, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test")
    requests = []
    chat._cache.clear()

    def recent(limit: int = 5):
        return [{"activity_id": 7, "distance_km": 25}]

    monkeypatch.setattr(chat.server, "get_recent_activities", recent)

    def respond(request):
        body = json.loads(request.content)
        requests.append(body)
        names = {s["function"]["name"] for s in body["tools"]}
        if len(requests) == 1:
            assert "search_app_records" in names and "get_recent_activities" not in names
            name, args = "get_garmin_tools", {}
        elif len(requests) == 2:
            assert "get_recent_activities" in names
            name, args = "get_recent_activities", {"limit": 1}
        else:
            assert json.loads(body["messages"][-1]["content"])[0]["distance_km"] == 25
            delta = {"content": "Your Garmin ride covered 25 km."}
            return httpx.Response(200, text="data: " + json.dumps({
                "choices": [{"delta": delta}],
            }) + "\n\n")
        delta = {"tool_calls": [{"index": 0, "id": str(len(requests)), "function": {
            "name": name, "arguments": json.dumps(args),
        }}]}
        return httpx.Response(200, text="data: " + json.dumps({
            "choices": [{"delta": delta}],
        }) + "\n\n")

    real = httpx.AsyncClient
    monkeypatch.setattr(chat.httpx, "AsyncClient", lambda **kw: real(
        transport=httpx.MockTransport(respond), **kw,
    ))

    async def check():
        return [event async for event in chat._events(chat.ChatRequest(message="My Garmin ride?"))]

    assert any("25 km" in event for event in asyncio.run(check()))
    assert len(requests) == 3
