import json
import uuid

import pytest

import agent_core

REQUIRED_KEYS = {"task_id", "action", "parameters", "status", "message"}


class ScriptedPlanner:
    """按调用顺序返回预设计划，并记录每次收到的规划输入。"""

    def __init__(self, plans):
        self.plans = plans
        self.prompts = []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        index = min(len(self.prompts) - 1, len(self.plans) - 1)
        return self.plans[index]


def make_tool_result(action, parameters, status="success", message="", task_id=None):
    return {
        "task_id": task_id or str(uuid.uuid4()),
        "action": action,
        "parameters": parameters,
        "status": status,
        "message": message,
    }


def test_normalize_plan_fills_contract_and_uses_pending():
    tasks = agent_core._normalize_plan(
        {"plan": [{"action": " move_to ", "params": {"x": 1, "y": 2}}]}
    )
    assert len(tasks) == 1
    task = tasks[0]
    assert REQUIRED_KEYS <= set(task)
    assert task["action"] == "move_to"
    assert task["parameters"] == {"x": 1, "y": 2}
    assert task["status"] == "pending"
    assert task["message"]
    assert str(uuid.UUID(task["task_id"])) == task["task_id"]


def test_normalize_plan_accepts_bare_list_and_keeps_pending():
    tasks = agent_core._normalize_plan(
        [{"task_id": "not-a-uuid", "action": "scan", "parameters": {}}]
    )
    assert tasks[0]["status"] == "pending"
    assert str(uuid.UUID(tasks[0]["task_id"])) == tasks[0]["task_id"]


@pytest.mark.parametrize(
    "raw",
    [
        [{"parameters": {}}],
        [{"action": "move_to", "parameters": "bad"}],
        [{"action": "  ", "parameters": {}}],
        ["not-a-dict"],
        "not-a-list",
    ],
)
def test_normalize_plan_rejects_invalid_tasks(raw):
    with pytest.raises(ValueError):
        agent_core._normalize_plan(raw)


def test_default_tools_cover_documented_actions():
    tools = agent_core._default_tools()
    assert {"move_to", "scan", "scan_area", "grab", "grab_object", "return_base"} <= set(tools)


def test_successful_flow_returns_contract_and_emits_events(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)
    events = []

    def move_to(x, y, task_id=None):
        return make_tool_result(
            "move_to", {"x": x, "y": y}, "success", "已到达", task_id=task_id
        )

    planner = ScriptedPlanner(
        [[{"action": "move_to", "parameters": {"x": 10, "y": 20}}]]
    )
    result = agent_core.execute_instruction(
        "去废墟拿水", planner=planner, tools={"move_to": move_to}, on_event=events.append
    )

    assert result["status"] == "success"
    assert REQUIRED_KEYS <= set(result)
    assert result["parameters"]["replans"] == 0
    assert len(result["parameters"]["execution_log"]) == 1
    assert [event["type"] for event in events] == ["tool"]
    event = events[0]
    assert event["status"] == "success"
    assert event["action"] == "move_to"
    assert event["parameters"] == {"x": 10, "y": 20}
    assert event["time"] and event["timestamp"] and event["message"]


def test_grab_item_is_filtered_for_old_tool_signature(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)
    received = {}

    def grab_object(task_id=None):  # 旧版 B 没有 item 参数
        received["task_id"] = task_id
        return make_tool_result("grab_object", {}, "success", "抓取成功", task_id)

    planner = ScriptedPlanner(
        [[{"action": "grab", "parameters": {"item": "水"}}]]
    )
    result = agent_core.execute_instruction(
        "去废墟拿水", planner=planner, tools={"grab": grab_object}
    )
    assert result["status"] == "success"
    assert received["task_id"]


def test_grab_item_reaches_new_tool_with_kwargs(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)
    received = {}

    def grab_object(item=None, task_id=None, **kwargs):  # 新版 B 接受 **kwargs
        received["item"] = item
        return make_tool_result("grab_object", {}, "success", "抓取成功", task_id)

    planner = ScriptedPlanner(
        [[{"action": "grab", "parameters": {"item": "水"}}]]
    )
    result = agent_core.execute_instruction(
        "去废墟拿水", planner=planner, tools={"grab": grab_object}
    )
    assert result["status"] == "success"
    assert received["item"] == "水"
def test_failed_tool_triggers_replan_with_failure_reason(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)
    events = []

    def move_to(x, y, task_id=None):
        if x == 99:
            return make_tool_result(
                "move_to", {"x": x, "y": y}, "failed",
                "障碍物阻挡：目标前方有坍塌墙体", task_id,
            )
        return make_tool_result(
            "move_to", {"x": x, "y": y}, "success", "已到达", task_id
        )

    planner = ScriptedPlanner([
        [{"action": "move_to", "parameters": {"x": 99, "y": 99}, "message": "直穿废墟"}],
        [{"action": "move_to", "parameters": {"x": 12, "y": 8}, "message": "改走东侧"}],
    ])
    result = agent_core.execute_instruction(
        "去废墟拿水", planner=planner, tools={"move_to": move_to},
        on_event=events.append,
    )

    assert result["status"] == "success"
    assert result["parameters"]["replans"] == 1
    assert len(planner.prompts) == 2
    assert "去废墟拿水" in planner.prompts[1]
    assert "障碍物阻挡" in planner.prompts[1]

    log = result["parameters"]["execution_log"]
    assert [item["action"] for item in log] == ["move_to", "replan", "move_to"]
    assert [item["status"] for item in log] == ["failed", "success", "success"]
    assert log[1]["parameters"]["attempt"] == 1
    assert log[1]["parameters"]["failed_task_id"] == log[0]["task_id"]

    assert [event["type"] for event in events] == ["tool", "replan", "tool"]
    assert [event["status"] for event in events] == ["failed", "success", "success"]


def test_max_replans_reached_returns_failed(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)

    def move_to(x, y, task_id=None):
        return make_tool_result(
            "move_to", {"x": x, "y": y}, "failed", "障碍物阻挡", task_id
        )

    planner = ScriptedPlanner([
        [{"action": "move_to", "parameters": {"x": 99, "y": 99}}],
    ])
    result = agent_core.execute_instruction(
        "去废墟拿水", planner=planner, tools={"move_to": move_to}, max_replans=1
    )
    assert result["status"] == "failed"
    assert result["parameters"]["replans"] == 1
    assert "重规划次数已达上限" in result["message"]
    assert len(planner.prompts) == 2


def test_zero_replans_fails_without_calling_planner_again(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)
    planner = ScriptedPlanner([
        [{"action": "move_to", "parameters": {"x": 99, "y": 99}}],
    ])
    result = agent_core.execute_instruction(
        "去废墟拿水",
        planner=planner,
        tools={"move_to": lambda x, y, task_id=None: make_tool_result(
            "move_to", {"x": x, "y": y}, "failed", "障碍物阻挡", task_id
        )},
        max_replans=0,
    )
    assert result["status"] == "failed"
    assert result["parameters"]["replans"] == 0
    assert len(planner.prompts) == 1


def test_unknown_action_triggers_replan(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)
    planner = ScriptedPlanner([
        [{"action": "fly", "parameters": {}}],
        [{"action": "move_to", "parameters": {"x": 1, "y": 2}}],
    ])
    result = agent_core.execute_instruction(
        "去废墟拿水",
        planner=planner,
        tools={"move_to": lambda x, y, task_id=None: make_tool_result(
            "move_to", {"x": x, "y": y}, "success", "ok", task_id
        )},
    )
    assert result["status"] == "success"
    assert result["parameters"]["replans"] == 1
    assert "未知动作：fly" in planner.prompts[1]


def test_tool_exception_triggers_replan(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)

    def boom(task_id=None):
        raise RuntimeError("电机过载")

    planner = ScriptedPlanner([
        [{"action": "boom", "parameters": {}}],
        [{"action": "move_to", "parameters": {"x": 1, "y": 2}}],
    ])
    result = agent_core.execute_instruction(
        "去废墟拿水",
        planner=planner,
        tools={
            "boom": boom,
            "move_to": lambda x, y, task_id=None: make_tool_result(
                "move_to", {"x": x, "y": y}, "success", "ok", task_id
            ),
        },
    )
    assert result["status"] == "success"
    assert result["parameters"]["replans"] == 1
    assert "工具调用异常：电机过载" in planner.prompts[1]

def test_invalid_tool_status_is_normalized_to_failed(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)

    def weird(task_id=None):
        return make_tool_result("weird", {}, "pending", "状态写错了", task_id)

    planner = ScriptedPlanner([
        [{"action": "weird", "parameters": {}}],
        [{"action": "scan", "parameters": {}}],
    ])
    result = agent_core.execute_instruction(
        "检查状态",
        planner=planner,
        tools={
            "weird": weird,
            "scan": lambda task_id=None: make_tool_result(
                "scan", {}, "success", "扫描完成", task_id
            ),
        },
    )
    first = result["parameters"]["execution_log"][0]
    assert first["status"] == "failed"
    assert "无效的任务状态" in first["message"]
    assert result["status"] == "success"
    assert result["parameters"]["replans"] == 1


def test_on_event_callback_error_does_not_abort(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)

    def broken_callback(event):
        raise ValueError("前端回调异常")

    planner = ScriptedPlanner([[{"action": "scan", "parameters": {}}]])
    result = agent_core.execute_instruction(
        "扫描环境",
        planner=planner,
        tools={"scan": lambda task_id=None: make_tool_result(
            "scan", {}, "success", "扫描完成", task_id
        )},
        on_event=broken_callback,
    )
    assert result["status"] == "success"


def test_replan_without_tasks_returns_failed(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)
    planner = ScriptedPlanner([
        [{"action": "scan", "parameters": {}}],
        {"plan": []},
    ])
    result = agent_core.execute_instruction(
        "扫描环境",
        planner=planner,
        tools={"scan": lambda task_id=None: make_tool_result(
            "scan", {}, "failed", "传感器故障", task_id
        )},
    )
    assert result["status"] == "failed"
    assert result["parameters"]["replans"] == 1
    assert "重规划未返回后续任务" in result["message"]


def test_real_sim_tools_blocked_then_replan_recovers(monkeypatch):
    from app import sim_tools

    monkeypatch.setattr(sim_tools, "SIM_FAIL_RATE", 0.0)
    monkeypatch.setattr(sim_tools, "SIM_LATENCY", 0.0)
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)

    planner = ScriptedPlanner([
        [{"action": "move_to", "parameters": {"x": 99, "y": 99}}],
        [
            {"action": "move_to", "parameters": {"x": 12, "y": 8}},
            {"action": "scan", "parameters": {}},
            {"action": "grab", "parameters": {"item": "水"}},
            {"action": "return_base", "parameters": {}},
        ],
    ])
    result = agent_core.execute_instruction("去废墟拿水", planner=planner)

    assert result["status"] == "success"
    assert result["parameters"]["replans"] == 1
    log = result["parameters"]["execution_log"]
    assert log[0]["status"] == "failed"
    assert "障碍物" in log[0]["message"]
    assert all(item["status"] == "success" for item in log[2:])


def test_execute_instruction_validates_arguments():
    with pytest.raises(ValueError):
        agent_core.execute_instruction("   ")
    with pytest.raises(ValueError):
        agent_core.execute_instruction("去废墟拿水", max_replans=-1)


def test_emit_log_prints_unified_json(capsys):
    entry = {
        "task_id": str(uuid.uuid4()),
        "action": "scan",
        "parameters": {},
        "status": "success",
        "message": "扫描完成",
    }
    agent_core._emit_log(entry)
    output = capsys.readouterr().out.strip().splitlines()[-1]
    record = json.loads(output)
    assert record["timestamp"]
    assert record["result"] == entry

