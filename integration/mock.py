"""离线演示规划器。

按当前代码能力自动选择剧本，保证任何时候都能稳定演示：

- 复杂版：地震灾后 8 步救援流程（无人机搜索 → 定位 → 优先级 → 无人车调度 →
  路径规划 → 行进 → 递送 → 回传）。第 5 步 plan_path 走西侧主干道，
  被倒塌建筑阻断；重规划改走东侧通道，最终两名被困人员获救。
  仅在组员 B 提供新工具、组员 C 注册新动作之后启用。
- 基础版：现有的 4 个动作剧本，用于过渡期。

剧本里的 depends_on 使用 T1 / T2 这样的短 ID，生成计划时统一重写为 UUID。
"""

from __future__ import annotations

import uuid
from typing import Any

# 复杂版：第一次规划，8 步全流程，T5 故意走西侧被阻断
COMPLEX_PLANS: list[list[dict[str, Any]]] = [
    [
        {
            "key": "T1",
            "action": "uav_search",
            "device": "uav_1",
            "depends_on": [],
            "priority": 1,
            "parameters": {"area": "residential_zone", "radius": 40},
            "message": "调度无人机对居民区开展区域搜索",
        },
        {
            "key": "T2",
            "action": "dispatch_ugv",
            "device": "ugv_1",
            "depends_on": [],
            "priority": 2,
            "parameters": {"supplies": ["medical_kit", "water"]},
            "message": "无人车装载急救物资待命",
        },
        {
            "key": "T3",
            "action": "locate_survivors",
            "device": "uav_1",
            "depends_on": ["T1"],
            "priority": 1,
            "parameters": {},
            "message": "识别并定位被困人员",
        },
        {
            "key": "T4",
            "action": "prioritize_targets",
            "device": "system",
            "depends_on": ["T3"],
            "priority": 2,
            "parameters": {},
            "message": "确定救援目标与优先级",
        },
        {
            "key": "T5",
            "action": "plan_path",
            "device": "system",
            "depends_on": ["T2", "T4"],
            "priority": 3,
            "parameters": {"targets": "priority_order", "route_hint": "west_direct"},
            "message": "规划无人车避障路径（首次选择西侧主干道）",
        },
        {
            "key": "T6",
            "action": "move_to",
            "device": "ugv_1",
            "depends_on": ["T5"],
            "priority": 3,
            "parameters": {"target": "priority_order"},
            "message": "无人车按路径前往被困人员位置",
        },
        {
            "key": "T7",
            "action": "deliver_supply",
            "device": "ugv_1",
            "depends_on": ["T6"],
            "priority": 3,
            "parameters": {
                "target": "priority_order",
                "supplies": ["medical_kit", "water"],
            },
            "message": "向被困人员递送急救物资",
        },
        {
            "key": "T8",
            "action": "report_result",
            "device": "system",
            "depends_on": ["T7"],
            "priority": 4,
            "parameters": {},
            "message": "回传救援结果并判定任务完成",
        },
    ],
    # 重规划：西侧阻断，改走东侧通道，只保留剩余步骤
    [
        {
            "key": "T1",
            "action": "plan_path",
            "device": "system",
            "depends_on": [],
            "priority": 3,
            "parameters": {"targets": "priority_order", "route_hint": "east_corridor"},
            "message": "西侧主干道被阻断，改走东侧通道重新规划路径",
        },
        {
            "key": "T2",
            "action": "move_to",
            "device": "ugv_1",
            "depends_on": ["T1"],
            "priority": 3,
            "parameters": {"target": "priority_order", "route_hint": "east_corridor"},
            "message": "无人车沿东侧通道行驶",
        },
        {
            "key": "T3",
            "action": "deliver_supply",
            "device": "ugv_1",
            "depends_on": ["T2"],
            "priority": 3,
            "parameters": {
                "target": "priority_order",
                "supplies": ["medical_kit", "water"],
            },
            "message": "向被困人员递送急救物资",
        },
        {
            "key": "T4",
            "action": "report_result",
            "device": "system",
            "depends_on": ["T3"],
            "priority": 4,
            "parameters": {},
            "message": "回传救援结果并判定任务完成",
        },
    ],
]

# 基础版：新工具尚未就绪时使用，保证演示不断档
LEGACY_PLANS: list[list[dict[str, Any]]] = [
    [
        {"action": "move_to", "parameters": {"x": 99, "y": 99}, "message": "直穿废墟中心前往水源"},
        {"action": "scan", "parameters": {}, "message": "扫描周边环境"},
        {"action": "grab", "parameters": {"item": "水"}, "message": "抓取饮用水"},
        {"action": "return_base", "parameters": {}, "message": "返回基地"},
    ],
    [
        {"action": "move_to", "parameters": {"x": 12, "y": 8}, "message": "改走废墟东侧通道"},
        {"action": "grab", "parameters": {"item": "水"}, "message": "抓取饮用水"},
        {"action": "return_base", "parameters": {}, "message": "返回基地"},
    ],
    [
        {"action": "return_base", "parameters": {}, "message": "剩余任务：返回基地"},
    ],
]


def _complex_ready() -> bool:
    """复杂剧本要求三个条件同时成立，缺一不可。"""
    try:
        import inspect

        import agent_core
        from app import sim_tools

        # 1. B 提供新工具
        if not hasattr(sim_tools, "uav_search"):
            return False
        # 2. C 注册了新动作
        if "uav_search" not in agent_core._default_tools():
            return False
        # 3. move_to 能在只给 target 的情况下调用（x、y 必须有默认值）
        signature = inspect.signature(sim_tools.move_to)
        for name in ("x", "y"):
            parameter = signature.parameters.get(name)
            if parameter is not None and parameter.default is inspect.Parameter.empty:
                return False
        return True
    except Exception:
        return False


def materialize(script: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把剧本转成带 UUID 的规划任务，并把 depends_on 的短 ID 重写为 UUID。"""
    id_map = {task["key"]: str(uuid.uuid4()) for task in script if task.get("key")}
    tasks: list[dict[str, Any]] = []
    for task in script:
        tasks.append(
            {
                "task_id": id_map.get(task.get("key"), str(uuid.uuid4())),
                "action": task["action"],
                "parameters": dict(task.get("parameters", {})),
                "status": "pending",
                "message": task.get("message", ""),
                "device": task.get("device", "system"),
                "depends_on": [id_map[key] for key in task.get("depends_on", [])],
                "priority": task.get("priority", 3),
            }
        )
    return tasks


class MockPlanner:
    """按预设剧本返回计划，调用次数决定返回第几份。"""

    def __init__(self) -> None:
        self.calls = 0
        self.scripts = COMPLEX_PLANS if _complex_ready() else LEGACY_PLANS

    @property
    def scenario(self) -> str:
        return "earthquake_residential" if self.scripts is COMPLEX_PLANS else "legacy"

    def __call__(self, prompt: str) -> list[dict[str, Any]]:
        index = min(self.calls, len(self.scripts) - 1)
        self.calls += 1
        return materialize(self.scripts[index])
