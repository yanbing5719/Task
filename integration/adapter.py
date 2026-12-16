"""组员 D：联调适配层。

职责：
1. 把组员 A 的规划函数注入组员 C 的主控，不改 C 的代码；
2. 把 C 的执行过程转成前端可消费的事件流（新版走 on_event 回调，旧版接管 _emit_log）；
3. 把 C 的返回结果整理成界面可以直接渲染的结构。
"""

from __future__ import annotations

import copy
import inspect
import time
from datetime import datetime
from typing import Any, Callable

import agent_core

from .mock import MockPlanner

Event = dict[str, Any]
Planner = Callable[[str], list[dict[str, Any]]]


def _accepts_on_event() -> bool:
    """判断当前 agent_core 是否已经提供 on_event 回调。"""
    try:
        parameters = inspect.signature(agent_core.execute_instruction).parameters
    except (TypeError, ValueError):
        return False
    return "on_event" in parameters


def _stamp() -> str:
    return datetime.now().strftime("%H:%M:%S")


def configure_sim(fail_rate: float | None = None, latency: float | None = None) -> None:
    """调整组员 B 的仿真参数，方便控制演示时长和失败概率。"""
    from app import sim_tools

    if fail_rate is not None:
        sim_tools.SIM_FAIL_RATE = max(0.0, min(1.0, fail_rate))
    if latency is not None:
        sim_tools.SIM_LATENCY = max(0.0, latency)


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
    """执行一条救援指令，返回界面可直接渲染的结果。

    组员 C 目前用模块级 _emit_log 打印日志，这里临时接管它，
    把每一步转成事件回调给前端；同时记录每次规划器的输出（含重规划）。
    """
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
        emit(
            {
                "type": "replan" if entry.get("action") == "replan" else "tool",
                "time": _stamp(),
                "task_id": entry.get("task_id", ""),
                "action": entry.get("action", ""),
                "parameters": entry.get("parameters", {}),
                "status": entry.get("status", ""),
                "message": entry.get("message", ""),
            }
        )

    started = time.perf_counter()
    if _accepts_on_event():
        # 新版 agent_core 直接提供 on_event 回调
        raw = agent_core.execute_instruction(
            instruction,
            planner=recording_planner,
            max_replans=max_replans,
            on_event=to_event,
        )
    else:
        # 旧版没有 on_event，临时接管模块级 _emit_log
        original_emit_log = agent_core._emit_log
        agent_core._emit_log = to_event
        try:
            raw = agent_core.execute_instruction(
                instruction,
                planner=recording_planner,
                max_replans=max_replans,
            )
        finally:
            agent_core._emit_log = original_emit_log

    parameters = raw.get("parameters") or {}
    return {
        "task_id": raw.get("task_id", ""),
        "status": raw.get("status", "failed"),
        "message": raw.get("message", ""),
        "instruction": instruction,
        "planner": planner_name,
        "plans": plans,
        "events": events,
        "replans": parameters.get("replans", 0),
        "execution_log": parameters.get("execution_log", []),
        "elapsed": round(time.perf_counter() - started, 2),
    }


def summarize(result: dict[str, Any]) -> dict[str, Any]:
    """给界面用的统计口径，避免页面里到处重复算。"""
    tools = [e for e in result["events"] if e["type"] == "tool"]
    failures = [e for e in tools if e["status"] == "failed"]
    return {
        "steps": len(tools),
        "failures": len(failures),
        "replans": result.get("replans", 0),
        "elapsed": result.get("elapsed", 0.0),
        "status": result.get("status", "failed"),
    }
