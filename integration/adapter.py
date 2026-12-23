"""组员 D：联调适配层。

职责：
1. 把组员 A 的规划函数注入组员 C 的主控，不改 C 的代码；
2. 通过组员 C 的 on_event 回调把执行过程转成前端可消费的事件流；
3. 把 C 的返回结果整理成界面可以直接渲染的结构。
"""

from __future__ import annotations

import copy
import time
from datetime import datetime
from typing import Any, Callable

import agent_core

from .mock import MockPlanner

Event = dict[str, Any]
Planner = Callable[[str], list[dict[str, Any]]]


def _stamp() -> str:
    return datetime.now().strftime("%H:%M:%S")


def snapshot() -> dict[str, Any]:
    """取当前仿真世界快照。

    组员 B 还没提供 ``get_world_snapshot`` 时返回空 dict，
    界面据此判断是否绘制地图。
    """
    try:
        from app import sim_tools

        getter = getattr(sim_tools, "get_world_snapshot", None)
        if getter is None:
            return {}
        return copy.deepcopy(getter())
    except Exception:
        return {}


def configure_sim(fail_rate: float | None = None, latency: float | None = None) -> None:
    """调整组员 B 的仿真参数，并重置世界到指定场景。"""
    from app import sim_tools

    if fail_rate is not None:
        sim_tools.SIM_FAIL_RATE = max(0.0, min(1.0, fail_rate))
    if latency is not None:
        sim_tools.SIM_LATENCY = max(0.0, latency)

    reset = getattr(sim_tools, "reset_simulation", None)
    if reset is not None:
        try:
            reset(scenario="earthquake_residential")
        except TypeError:
            reset()


def resolve_planner(mode: str) -> tuple[Planner, str, str | None]:
    """返回 (规划函数, 展示名, 警告信息)。

    在线规划的依赖或网络不可用时自动降级到离线模拟，保证界面永远能跑。
    """
    if mode == "离线模拟":
        return MockPlanner(), "离线模拟规划器", None
    try:
        from llm_service import plan_tasks

        return plan_tasks, "在线大模型规划器", None
    except Exception as error:
        return MockPlanner(), "离线模拟规划器（已降级）", f"在线规划器不可用，已降级：{error}"


def run_instruction(
    instruction: str,
    *,
    planner: Planner,
    planner_name: str = "",
    max_replans: int = 3,
    on_event: Callable[[Event], None] | None = None,
) -> dict[str, Any]:
    """执行一条救援指令，返回界面可直接渲染的结果。"""
    events: list[Event] = []
    plans: list[dict[str, Any]] = []

    def emit(event: Event) -> None:
        events.append(event)
        if on_event is not None:
            on_event(event)

    def recording_planner(prompt: str) -> list[dict[str, Any]]:
        kind = "initial" if not plans else "replan"
        tasks = planner(prompt)
        plans.append({"kind": kind, "index": len(plans) + 1, "tasks": copy.deepcopy(tasks)})
        emit({"type": "plan", "time": _stamp(), "kind": kind, "index": len(plans), "tasks": tasks})
        return tasks

    def to_event(entry: dict[str, Any]) -> None:
        event = {
            "type": "replan" if entry.get("action") == "replan" else "tool",
            "time": entry.get("time") or _stamp(),
            "task_id": entry.get("task_id", ""),
            "action": entry.get("action", ""),
            "parameters": entry.get("parameters", {}),
            "status": entry.get("status", ""),
            "message": entry.get("message", ""),
            "device": entry.get("device", ""),
            "depends_on": entry.get("depends_on", []),
            "priority": entry.get("priority"),
        }
        # 每一步执行完拍一张世界快照，供界面做回放
        if event["type"] == "tool":
            event["world"] = snapshot()
        emit(event)

    started = time.perf_counter()
    raw = agent_core.execute_instruction(
        instruction,
        planner=recording_planner,
        max_replans=max_replans,
        on_event=to_event,
    )

    parameters = raw.get("parameters") or {}
    world = snapshot()
    result: dict[str, Any] = {
        "task_id": raw.get("task_id", ""),
        "status": raw.get("status", "failed"),
        "message": raw.get("message", ""),
        "instruction": instruction,
        "planner": planner_name,
        "plans": plans,
        "events": events,
        "replans": parameters.get("replans", 0),
        "execution_log": parameters.get("execution_log", []),
        "world": world,
        "elapsed": round(time.perf_counter() - started, 2),
    }
    result["summary"] = summarize(result)
    return result


def summarize(result: dict[str, Any]) -> dict[str, Any]:
    """给界面用的统计口径，避免页面里到处重复算。"""
    tools = [e for e in result["events"] if e["type"] == "tool"]
    failures = [e for e in tools if e["status"] == "failed"]
    plans = result.get("plans") or []
    initial_tasks = plans[0]["tasks"] if plans else []
    world = result.get("world") or {}
    victims = world.get("victims") or []
    return {
        "steps": len(tools),
        "failures": len(failures),
        "replans": result.get("replans", 0),
        "elapsed": result.get("elapsed", 0.0),
        "status": result.get("status", "failed"),
        "tasks_total": len(initial_tasks),
        "tasks_done": len([e for e in tools if e["status"] == "success"]),
        "victims_rescued": len([v for v in victims if v.get("status") == "rescued"]),
        "supplies_delivered": len(
            [
                e
                for e in tools
                if e["action"] == "deliver_supply" and e["status"] == "success"
            ]
        ),
    }
