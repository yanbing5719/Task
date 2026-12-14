"""组员 D 的契约检查。

目的：A / B / C 的代码合并进来之后，先跑一遍这里，
确认数据结构、动作名、返回字段还能拼在一起。
"""

from __future__ import annotations

import pytest

import agent_core
from app import sim_tools
from integration.adapter import configure_sim, run_instruction
from integration.mock import MockPlanner

REQUIRED_KEYS = {"task_id", "action", "parameters", "status", "message"}
ALLOWED_STATUS = {"success", "failed"}

# llm_service 的 Prompt 里告诉模型的可用动作
DOCUMENTED_ACTIONS = {"move_to", "scan", "grab", "return_base"}


def test_normalize_plan_fills_contract():
    tasks = agent_core._normalize_plan(
        [{"action": "move_to", "parameters": {"x": 1, "y": 2}}]
    )
    assert len(tasks) == 1
    assert REQUIRED_KEYS <= set(tasks[0])
    assert tasks[0]["status"] in ALLOWED_STATUS


def test_normalize_plan_rejects_missing_action():
    with pytest.raises(ValueError):
        agent_core._normalize_plan([{"parameters": {}}])


def test_planner_actions_are_routable():
    tools = agent_core._default_tools()
    assert DOCUMENTED_ACTIONS <= set(tools)


def test_tools_return_contract(monkeypatch):
    monkeypatch.setattr(sim_tools, "SIM_FAIL_RATE", 0.0)
    monkeypatch.setattr(sim_tools, "SIM_LATENCY", 0.0)

    cases = [
        (sim_tools.move_to, {"x": 10, "y": 20}),
        (sim_tools.scan_area, {}),
        (sim_tools.grab_object, {}),
        (sim_tools.return_base, {}),
    ]
    for func, kwargs in cases:
        result = func(**kwargs)
        assert REQUIRED_KEYS <= set(result)
        assert result["status"] in ALLOWED_STATUS


def test_failed_tool_triggers_replan_and_recovers():
    configure_sim(fail_rate=0.0, latency=0.0)
    result = run_instruction("去废墟拿水", planner=MockPlanner(), max_replans=3)

    assert result["status"] == "success"
    assert result["replans"] == 1
    assert [plan["kind"] for plan in result["plans"]] == ["initial", "replan"]
    assert any(
        event["type"] == "tool" and event["status"] == "failed"
        for event in result["events"]
    )
