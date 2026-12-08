import json
from pathlib import Path
from typing import Any

import anyio
import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from garmin_coach import server
from garmin_coach.auth import REAUTH_MESSAGE
from garmin_coach.client import ReauthRequiredError

FIXTURES = Path(__file__).parent / "fixtures"


class FakeGarminClient:
    def persist_tokens(self) -> None:
        pass

    """Stands in for GarminClient; no network."""

    def __init__(self, activities: list[dict[str, Any]] | Exception) -> None:
        self._activities = activities
        self.last_limit: int | None = None
        self.canned: dict[str, Any] = {}
        self.calls: list[str] = []

    def recent_cycling_activities(self, limit: int = 5) -> list[dict[str, Any]]:
        self.last_limit = limit
        if isinstance(self._activities, Exception):
            raise self._activities
        return self._activities[:limit]

    def __getattr__(self, name: str) -> Any:
        if name not in self.canned:
            raise AttributeError(name)

        def method(*args: Any, **kwargs: Any) -> Any:
            self.calls.append(name)
            value = self.canned[name]
            if isinstance(value, Exception):
                raise value
            return value

        return method


@pytest.fixture(autouse=True)
def reset_client_cache():
    server._drop_client()
    yield
    server._drop_client()


def install_fake(monkeypatch: pytest.MonkeyPatch, fake: FakeGarminClient) -> None:
    monkeypatch.setattr(server, "_cached_client", fake)


def load_fixture() -> list[dict[str, Any]]:
    return json.loads((FIXTURES / "activity_list.json").read_text())


def test_tool_returns_normalized_dicts(monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake(monkeypatch, FakeGarminClient(load_fixture()))

    rides = server.get_recent_activities(limit=5)

    assert len(rides) == 3
    first = rides[0]
    assert first["distance_km"] == 46.28
    assert first["normalized_power_w"] == 204.0
    assert first["source"] == "garmin"
    assert "no L/R balance" in first["power_note"]
    # raw Garmin keys must not leak through
    assert "activityName" not in first and "startTimeGMT" not in first


def test_limit_is_clamped(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGarminClient(load_fixture())
    install_fake(monkeypatch, fake)

    server.get_recent_activities(limit=0)
    assert fake.last_limit == 1
    server.get_recent_activities(limit=999)
    assert fake.last_limit == server.MAX_LIMIT


def test_reauth_error_is_actionable_and_drops_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake(monkeypatch, FakeGarminClient(ReauthRequiredError(REAUTH_MESSAGE)))

    with pytest.raises(RuntimeError, match="garmin-setup"):
        server.get_recent_activities()
    # cache dropped so a later call can pick up fresh tokens
    assert server._cached_client is None


EXPECTED_TOOLS = {
    "get_recent_activities",
    "get_activity_summary",
    "get_activity_splits",
    "get_activity_power_data",
    "get_activity_heart_rate_data",
    "get_activity_details",
    "compare_activities",
    "get_training_status",
    "get_training_readiness",
    "get_recovery_time",
    "get_hrv_history",
    "get_sleep_history",
    "get_resting_heart_rate_history",
    "get_vo2_max",
    "get_fitness_age",
    "get_current_ftp",
    "get_weekly_training_summary",
    "get_training_plan_context",
    "get_courses",
    "get_activity_weather",
    "get_weather_forecast",
}


def test_mcp_protocol_lists_all_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake(monkeypatch, FakeGarminClient(load_fixture()))

    async def run() -> None:
        async with create_connected_server_and_client_session(server.mcp) as session:
            tools = await session.list_tools()
            assert {t.name for t in tools.tools} == EXPECTED_TOOLS

            prompts = await session.list_prompts()
            assert "plan_week" in {p.name for p in prompts.prompts}

            result = await session.call_tool("get_recent_activities", {"limit": 2})
            assert not result.isError
            payload = json.loads(result.content[0].text)
            ride = payload[0] if isinstance(payload, list) else payload
            assert ride["activity_id"] == 100000001

    anyio.run(run)


def load_json(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


def test_recovery_time_reports_unavailable_without_watch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeGarminClient([])
    fake.canned["training_readiness"] = []
    install_fake(monkeypatch, fake)

    result = server.get_recovery_time("2026-07-16")
    assert result["available"] is False
    assert result["recovery_time_h"] is None
    assert "not exposed" in result["note"]


def test_recovery_time_extracted_from_readiness(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGarminClient([])
    fake.canned["training_readiness"] = [{"score": 61, "recoveryTime": 18, "level": "MODERATE"}]
    install_fake(monkeypatch, fake)

    result = server.get_recovery_time("2026-07-16")
    assert result["available"] is True
    assert result["recovery_time_h"] == 18.0


def test_fitness_age_reads_dedicated_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGarminClient([])
    fake.canned["fitness_age"] = load_json("fitness_age.json")
    install_fake(monkeypatch, fake)

    result = server.get_fitness_age("2026-07-16")
    assert result["fitness_age"] == 18.0
    assert result["chronological_age"] == 24.0
    assert result["components"]["vigorous_days_per_week"] == {"value": 2.3, "target": 3.0}
    assert result["components"]["resting_hr_bpm"] == {"value": 53.0, "target": None}
    assert result["components"]["bmi"]["target"] == 20.7
    assert "get_vo2_max" in result["note"]


def test_fitness_age_missing_data_yields_none_not_guesses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeGarminClient([])
    fake.canned["fitness_age"] = {}
    install_fake(monkeypatch, fake)

    result = server.get_fitness_age("2026-07-16")
    assert result["fitness_age"] is None
    assert result["components"]["bmi"] is None
    assert result["last_updated"] is None


def test_hrv_history_separates_missing_days(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGarminClient([])
    fake.canned["hrv_daily"] = load_json("hrv_data.json")
    install_fake(monkeypatch, fake)

    result = server.get_hrv_history(days=3, end_date="2026-07-16")
    assert len(result["days"]) == 3  # same canned payload for each date
    assert result["missing_dates"] == []
    assert len(fake.calls) == 3


def test_sleep_history_lists_unrecorded_nights(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGarminClient([])
    fake.canned["sleep_daily"] = {"dailySleepDTO": {"sleepTimeSeconds": None}}
    install_fake(monkeypatch, fake)

    result = server.get_sleep_history(days=2, end_date="2026-07-16")
    assert result["nights"] == []
    assert result["missing_dates"] == ["2026-07-15", "2026-07-16"]


def test_invalid_date_raises_readable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake(monkeypatch, FakeGarminClient([]))
    with pytest.raises(RuntimeError, match="YYYY-MM-DD"):
        server.get_training_status("July 16th")


def test_weekly_summary_covers_requested_weeks(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGarminClient([])
    fake.canned["cycling_activities_by_date"] = load_fixture()[:2]  # rides within range
    install_fake(monkeypatch, fake)

    result = server.get_weekly_training_summary(weeks=2, end_date="2026-07-16")
    assert result["range_start"] == "2026-07-06"  # Monday of the earlier week
    assert result["range_end"] == "2026-07-16"
    assert len(result["weeks"]) == 2
    assert result["weeks"][0]["week_start"] == "2026-07-13"
    assert "TSS is unavailable" in result["note"]


def test_plan_context_bundles_all_sections(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGarminClient([])
    fake.canned["cycling_ftp"] = load_json("cycling_ftp.json")
    fake.canned["max_metrics"] = load_json("max_metrics.json")
    fake.canned["training_status"] = load_json("training_status.json")
    fake.canned["cycling_activities_by_date"] = load_fixture()[:2]
    fake.canned["sleep_daily"] = load_json("sleep_data.json")
    fake.canned["hrv_daily"] = load_json("hrv_data.json")
    fake.canned["rhr_daily"] = load_json("rhr_day.json")
    install_fake(monkeypatch, fake)

    ctx = server.get_training_plan_context(wellness_days=2)

    assert ctx["ftp"]["ftp_w"] == 240.0
    assert ctx["vo2max"]["vo2max_cycling"] == 48.5
    assert ctx["training_status"]["acwr_status"] == "OPTIMAL"
    assert ctx["last_14_days"]["ride_count"] == 2
    assert ctx["last_14_days"]["total_training_load"] == 173.4
    assert len(ctx["recent_sleep"]) == 2
    assert len(ctx["recent_hrv"]) == 2
    assert len(ctx["recent_resting_hr"]) == 2
    assert any("no L/R balance" in n for n in ctx["notes"])
    assert any("subjective" in n.lower() for n in ctx["notes"])


def test_plan_week_prompt_embeds_user_context() -> None:
    text = server.plan_week(goal="raise FTP to 310 by October", days_available="Tue/Thu/Sat/Sun")
    assert "raise FTP to 310" in text
    assert "Tue/Thu/Sat/Sun" in text
    assert "easier alternative" in text.lower()
    assert "no L/R balance" in text
    assert "Do not schedule or upload workouts" in text


def test_history_days_clamped_to_max(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGarminClient([])
    fake.canned["rhr_daily"] = load_json("rhr_day.json")
    install_fake(monkeypatch, fake)

    result = server.get_resting_heart_rate_history(days=99, end_date="2026-07-16")
    assert len(fake.calls) == server.MAX_HISTORY_DAYS
    assert len(result["days"]) == server.MAX_HISTORY_DAYS
