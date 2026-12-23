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


def planned(action, parameters=None, *, task_id=None, **metadata):
    """构造一条合法规划任务；默认带 UUID，可按需附加元数据。"""
    task = {
        "task_id": task_id or str(uuid.uuid4()),
        "action": action,
        "parameters": parameters if parameters is not None else {},
    }
    task.update(metadata)
    return task


def test_normalize_plan_fills_contract_and_uses_pending():
    task_id = str(uuid.uuid4())
    tasks = agent_core._normalize_plan(
        {
            "plan": [
                {
                    "task_id": task_id,
                    "action": " move_to ",
                    "params": {"x": 1, "y": 2},
                }
            ]
        }
    )
    assert len(tasks) == 1
    task = tasks[0]
    assert REQUIRED_KEYS <= set(task)
    assert task["task_id"] == task_id
    assert task["action"] == "move_to"
    assert task["parameters"] == {"x": 1, "y": 2}
    assert task["status"] == "pending"
    assert task["message"]
    assert task["depends_on"] == []
    assert task["priority"] == agent_core.DEFAULT_PRIORITY


def test_normalize_plan_accepts_bare_list_and_keeps_pending():
    task_id = str(uuid.uuid4())
    tasks = agent_core._normalize_plan(
        [{"task_id": task_id, "action": "scan", "parameters": {}}]
    )
    assert tasks[0]["status"] == "pending"
    assert tasks[0]["task_id"] == task_id


def test_normalize_plan_preserves_metadata_and_dependencies():
    first_id = str(uuid.uuid4())
    second_id = str(uuid.uuid4())
    tasks = agent_core._normalize_plan(
        {
            "plan": [
                planned(
                    "uav_search",
                    {"area": "residential_zone"},
                    task_id=first_id,
                    device="uav_1",
                    priority=1,
                ),
                planned(
                    "locate_survivors",
                    {},
                    task_id=second_id,
                    device="uav_1",
                    depends_on=[first_id],
                    priority=2,
                ),
            ]
        }
    )
    assert tasks[0]["device"] == "uav_1"
    assert tasks[0]["priority"] == 1
    assert tasks[1]["device"] == "uav_1"
    assert tasks[1]["depends_on"] == [first_id]
    assert tasks[1]["priority"] == 2
    assert tasks[1]["status"] == "pending"


@pytest.mark.parametrize("bad_task_id", ["T1", "not-a-uuid", 123])
def test_normalize_plan_rejects_invalid_task_id(bad_task_id):
    raw = {"action": "scan", "parameters": {}, "task_id": bad_task_id}
    with pytest.raises(ValueError, match="UUID"):
        agent_core._normalize_plan([raw])


@pytest.mark.parametrize("missing", [None, ""])
def test_normalize_plan_generates_task_id_when_missing(missing):
    """规划器漏给 ID 时兜底生成，避免整次执行中断。"""
    raw = {"action": "scan", "parameters": {}}
    if missing is not None:
        raw["task_id"] = missing
    tasks = agent_core._normalize_plan([raw])
    assert agent_core._is_uuid(tasks[0]["task_id"])


def test_normalize_plan_rejects_short_dependency_reference():
    task_id = str(uuid.uuid4())
    raw = planned("scan", task_id=task_id, depends_on=["T1"])
    with pytest.raises(ValueError, match="同一份计划"):
        agent_core._normalize_plan([raw])


def test_normalize_plan_rejects_unknown_dependency():
    task_id = str(uuid.uuid4())
    unknown_id = str(uuid.uuid4())
    raw = planned("scan", task_id=task_id, depends_on=[unknown_id])
    with pytest.raises(ValueError, match="同一份计划"):
        agent_core._normalize_plan([raw])


def test_normalize_plan_rejects_duplicate_task_id():
    task_id = str(uuid.uuid4())
    with pytest.raises(ValueError, match="重复"):
        agent_core._normalize_plan(
            [planned("scan", task_id=task_id), planned("grab", task_id=task_id)]
        )


@pytest.mark.parametrize(
    "metadata",
    [
        {"depends_on": "not-a-list"},
        {"priority": 0},
        {"priority": 6},
        {"priority": "high"},
        {"priority": True},
        {"device": ""},
        {"device": 123},
    ],
)
def test_normalize_plan_rejects_invalid_metadata(metadata):
    with pytest.raises(ValueError):
        agent_core._normalize_plan([planned("scan", **metadata)])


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
    assert {
        "uav_search",
        "dispatch_ugv",
        "locate_survivors",
        "prioritize_targets",
        "plan_path",
        "move_to",
        "deliver_supply",
        "report_result",
        "scan",
        "scan_area",
        "grab",
        "grab_object",
        "return_base",
    } <= set(tools)


def test_successful_flow_returns_contract_and_emits_events(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)
    events = []

    def move_to(x, y, task_id=None):
        return make_tool_result(
            "move_to", {"x": x, "y": y}, "success", "已到达", task_id=task_id
        )

    task_id = str(uuid.uuid4())
    planner = ScriptedPlanner(
        [
            [
                planned(
                    "move_to",
                    {"x": 10, "y": 20},
                    task_id=task_id,
                    device="ugv_1",
                    priority=2,
                )
            ]
        ]
    )
    result = agent_core.execute_instruction(
        "去废墟拿水", planner=planner, tools={"move_to": move_to}, on_event=events.append
    )

    assert result["status"] == "success"
    assert REQUIRED_KEYS <= set(result)
    assert result["parameters"]["replans"] == 0
    assert len(result["parameters"]["execution_log"]) == 1
    assert result["parameters"]["completed_task_ids"] == [task_id]
    assert [event["type"] for event in events] == ["tool"]
    event = events[0]
    assert event["status"] == "success"
    assert event["action"] == "move_to"
    assert event["parameters"] == {"x": 10, "y": 20}
    assert event["time"] and event["timestamp"] and event["message"]
    assert event["device"] == "ugv_1"
    assert event["depends_on"] == []
    assert event["priority"] == 2


def test_grab_item_is_filtered_for_old_tool_signature(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)
    received = {}

    def grab_object(task_id=None):  # 旧版 B 没有 item/device 参数
        received["task_id"] = task_id
        return make_tool_result("grab_object", {}, "success", "抓取成功", task_id)

    planner = ScriptedPlanner(
        [[planned("grab", {"item": "水"}, device="ugv_1")]]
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
        received.update(kwargs)
        return make_tool_result("grab_object", {}, "success", "抓取成功", task_id)

    planner = ScriptedPlanner(
        [[planned("grab", {"item": "水"}, device="ugv_1")]]
    )
    result = agent_core.execute_instruction(
        "去废墟拿水", planner=planner, tools={"grab": grab_object}
    )
    assert result["status"] == "success"
    assert received["item"] == "水"
    assert received["device"] == "ugv_1"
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
        [planned("move_to", {"x": 99, "y": 99}, message="直穿废墟")],
        [planned("move_to", {"x": 12, "y": 8}, message="改走东侧")],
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
        [planned("move_to", {"x": 99, "y": 99})],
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
        [planned("move_to", {"x": 99, "y": 99})],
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
        [planned("fly")],
        [planned("move_to", {"x": 1, "y": 2})],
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
        [planned("boom")],
        [planned("move_to", {"x": 1, "y": 2})],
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
        [planned("weird")],
        [planned("scan")],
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

    planner = ScriptedPlanner([[planned("scan")]])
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
        [planned("scan")],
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
        [planned("move_to", {"x": 99, "y": 99})],
        [
            planned("move_to", {"x": 12, "y": 8}),
            planned("scan"),
            planned("grab", {"item": "水"}),
            planned("return_base"),
        ],
    ])
    result = agent_core.execute_instruction("去废墟拿水", planner=planner)

    assert result["status"] == "success"
    assert result["parameters"]["replans"] == 1
    log = result["parameters"]["execution_log"]
    assert log[0]["status"] == "failed"
    assert "障碍物" in log[0]["message"]
    assert all(item["status"] == "success" for item in log[2:])


def test_dependency_scheduler_respects_dependencies_and_priority(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)
    calls = []

    def recording_tool(name):
        def run(task_id=None, **kwargs):
            calls.append(name)
            return make_tool_result(name, kwargs, "success", "ok", task_id)

        return run

    first_id = str(uuid.uuid4())
    dependent_id = str(uuid.uuid4())
    urgent_id = str(uuid.uuid4())
    planner = ScriptedPlanner(
        [
            [
                planned(
                    "first",
                    {},
                    task_id=first_id,
                    device="uav_1",
                    priority=3,
                ),
                planned(
                    "dependent",
                    {},
                    task_id=dependent_id,
                    device="ugv_1",
                    depends_on=[first_id],
                    priority=1,
                ),
                planned(
                    "urgent",
                    {},
                    task_id=urgent_id,
                    device="uav_2",
                    priority=2,
                ),
            ]
        ]
    )
    events = []
    result = agent_core.execute_instruction(
        "调度测试",
        planner=planner,
        tools={
            "first": recording_tool("first"),
            "dependent": recording_tool("dependent"),
            "urgent": recording_tool("urgent"),
        },
        on_event=events.append,
    )

    assert result["status"] == "success"
    assert calls == ["urgent", "first", "dependent"]
    assert result["parameters"]["completed_task_ids"] == sorted(
        [first_id, dependent_id, urgent_id]
    )
    dependent_event = next(
        event for event in events if event["task_id"] == dependent_id
    )
    assert dependent_event["device"] == "ugv_1"
    assert dependent_event["depends_on"] == [first_id]
    assert dependent_event["priority"] == 1


def test_dependency_cycle_blocks_without_executing_tasks(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)
    calls = []

    def recording_tool(name):
        def run(task_id=None):
            calls.append(name)
            return make_tool_result(name, {}, "success", "ok", task_id)

        return run

    first_id = str(uuid.uuid4())
    second_id = str(uuid.uuid4())
    planner = ScriptedPlanner(
        [
            [
                planned(
                    "scan",
                    task_id=first_id,
                    depends_on=[second_id],
                ),
                planned(
                    "grab",
                    task_id=second_id,
                    depends_on=[first_id],
                ),
            ]
        ]
    )
    result = agent_core.execute_instruction(
        "循环依赖测试",
        planner=planner,
        tools={"scan": recording_tool("scan"), "grab": recording_tool("grab")},
    )

    assert result["status"] == "failed"
    assert "依赖" in result["message"]
    assert calls == []
    assert result["parameters"]["execution_log"] == []
    assert result["parameters"]["completed_task_ids"] == []


def test_tool_device_passthrough_and_task_id(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)
    received = {}
    task_id = str(uuid.uuid4())

    def uav_search(area=None, device=None, task_id=None):
        received.update(area=area, device=device, task_id=task_id)
        return make_tool_result("uav_search", {"area": area}, "success", "搜索完成", task_id)

    planner = ScriptedPlanner(
        [[planned("uav_search", {"area": "A"}, task_id=task_id, device="uav_1")]]
    )
    result = agent_core.execute_instruction(
        "搜索区域", planner=planner, tools={"uav_search": uav_search}
    )

    assert result["status"] == "success"
    assert received == {"area": "A", "device": "uav_1", "task_id": task_id}


def test_replan_includes_completed_and_remaining_tasks(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)
    calls = []

    def recording_tool(name, should_fail=False):
        def run(task_id=None, **kwargs):
            calls.append(name)
            if should_fail:
                return make_tool_result(
                    name, kwargs, "failed", "路径被阻断", task_id
                )
            return make_tool_result(name, kwargs, "success", "ok", task_id)

        return run

    first_id = str(uuid.uuid4())
    failed_id = str(uuid.uuid4())
    remaining_id = str(uuid.uuid4())
    replan_first_id = str(uuid.uuid4())
    replan_second_id = str(uuid.uuid4())
    planner = ScriptedPlanner(
        [
            [
                planned("a", {}, task_id=first_id, priority=1),
                planned("b", {}, task_id=failed_id, priority=2),
                planned("c", {}, task_id=remaining_id, priority=3),
            ],
            [
                planned("d", {}, task_id=replan_first_id, priority=1),
                planned(
                    "e",
                    {},
                    task_id=replan_second_id,
                    depends_on=[replan_first_id],
                    priority=2,
                ),
            ],
        ]
    )
    tools = {
        "a": recording_tool("a"),
        "b": recording_tool("b", should_fail=True),
        "c": recording_tool("c"),
        "d": recording_tool("d"),
        "e": recording_tool("e"),
    }
    events = []
    result = agent_core.execute_instruction(
        "重规划测试", planner=planner, tools=tools, on_event=events.append
    )

    assert result["status"] == "success"
    assert result["parameters"]["replans"] == 1
    assert calls == ["a", "b", "d", "e"]
    assert len(planner.prompts) == 2
    replan_prompt = planner.prompts[1]
    assert "路径被阻断" in replan_prompt
    assert first_id in replan_prompt
    assert remaining_id in replan_prompt
    assert "已完成任务 ID" in replan_prompt
    assert "剩余未执行任务" in replan_prompt

    log = result["parameters"]["execution_log"]
    assert [item["action"] for item in log] == ["a", "b", "replan", "d", "e"]
    assert [item["status"] for item in log] == [
        "success",
        "failed",
        "success",
        "success",
        "success",
    ]
    assert result["parameters"]["completed_task_ids"] == sorted(
        [first_id, replan_first_id, replan_second_id]
    )
    assert [event["type"] for event in events] == [
        "tool",
        "tool",
        "replan",
        "tool",
        "tool",
    ]
    replan_event = events[2]
    assert replan_event["device"] == "system"
    assert replan_event["depends_on"] == []
    assert replan_event["priority"] == agent_core.DEFAULT_PRIORITY


def test_replan_rejects_dependency_outside_new_plan(monkeypatch):
    monkeypatch.setattr(agent_core, "_emit_log", lambda entry: None)

    def scan(task_id=None):
        return make_tool_result("scan", {}, "success", "扫描完成", task_id)

    def move(task_id=None):
        return make_tool_result("move", {}, "failed", "路径被阻断", task_id)

    first_id = str(uuid.uuid4())
    failed_id = str(uuid.uuid4())
    replan_id = str(uuid.uuid4())
    planner = ScriptedPlanner(
        [
            [
                planned("scan", task_id=first_id),
                planned("move", task_id=failed_id),
            ],
            [
                planned(
                    "scan",
                    task_id=replan_id,
                    depends_on=[first_id],
                )
            ],
        ]
    )
    events = []
    result = agent_core.execute_instruction(
        "跨计划依赖测试",
        planner=planner,
        tools={"scan": scan, "move": move},
        on_event=events.append,
    )

    assert result["status"] == "failed"
    assert "重新规划失败" in result["message"]
    assert "同一份计划" in result["message"]
    assert result["parameters"]["replans"] == 1
    assert result["parameters"]["completed_task_ids"] == [first_id]
    assert [event["type"] for event in events] == ["tool", "tool", "replan"]
    assert events[-1]["status"] == "failed"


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

