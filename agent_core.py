"""Rescue task controller with a ReAct-style plan/act/observe/replan loop."""

from __future__ import annotations

import inspect
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

TaskResult = dict[str, Any]
Planner = Callable[[str], Any]
Tool = Callable[..., dict[str, Any]]
EventCallback = Callable[[dict[str, Any]], None]

logger = logging.getLogger(__name__)

DEFAULT_PRIORITY = 3
SUPPORTED_ACTIONS = (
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
)


def _new_task_id(value: Any = None) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        return str(uuid.uuid4())


def _is_uuid(value: Any) -> bool:
    """Return True only for a UUID-formatted string."""
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        uuid.UUID(value)
    except (ValueError, TypeError, AttributeError):
        return False
    return True


def _result(
    task_id: Any,
    action: str,
    parameters: dict[str, Any],
    status: str,
    message: str,
    *,
    allowed_statuses: set[str] | None = None,
) -> TaskResult:
    if not isinstance(parameters, dict):
        parameters = {}
    allowed = allowed_statuses or {"success", "failed"}
    if status not in allowed:
        message = (
            f"无效的任务状态，必须为 {' / '.join(sorted(allowed))}。原信息：{message}"
        )
        status = "failed"
    return {
        "task_id": _new_task_id(task_id),
        "action": action,
        "parameters": parameters,
        "status": status,
        "message": message,
    }


def _normalize_plan(raw_tasks: Any) -> list[TaskResult]:
    """Validate planner output as pending tasks with unified metadata.

    规划阶段任务尚未执行，因此 status 统一为 ``pending``；工具执行后的结果
    仍严格使用 ``success`` / ``failed``。

    ID 转换由规划器（组员 A）负责：``_normalize_plan`` 只校验 UUID 与依赖
    关系，不生成、也不改写任何 task_id。
    """
    if isinstance(raw_tasks, dict):
        for key in ("tasks", "actions", "plan", "data"):
            if key in raw_tasks:
                raw_tasks = raw_tasks[key]
                break
        else:
            raw_tasks = [raw_tasks]

    if not isinstance(raw_tasks, list):
        raise ValueError("规划器必须返回 JSON 对象或任务数组")

    parsed_tasks: list[dict[str, Any]] = []
    seen_task_ids: set[str] = set()

    for raw_task in raw_tasks:
        if not isinstance(raw_task, dict):
            raise ValueError("规划结果中的每个任务都必须是 JSON 对象")

        action = raw_task.get("action")
        if isinstance(action, str):
            action = action.strip()
        if not isinstance(action, str) or not action:
            raise ValueError("规划任务缺少有效的 action")

        parameters = raw_task.get("parameters", raw_task.get("params", {}))
        if parameters is None:
            parameters = {}
        if not isinstance(parameters, dict):
            raise ValueError(f"任务 {action} 的 parameters 必须是 JSON 对象")

        task_id = raw_task.get("task_id")
        if task_id in (None, ""):
            # 规划器漏给 ID 时兜底生成，避免整次执行因单个字段缺失而中断；
            # 已给出但不是 UUID 的情况仍然报错，防止短 ID 与依赖关系错位。
            task_id = str(uuid.uuid4())
        elif not _is_uuid(task_id):
            raise ValueError(
                f"任务 {action} 的 task_id 必须是 UUID 格式，实际为：{task_id!r}"
            )
        if task_id in seen_task_ids:
            raise ValueError(f"规划结果中存在重复的 task_id：{task_id}")
        seen_task_ids.add(task_id)

        depends_on = raw_task.get("depends_on", [])
        if depends_on is None:
            depends_on = []
        if not isinstance(depends_on, list):
            raise ValueError(f"任务 {task_id} 的 depends_on 必须是数组")

        device = raw_task.get("device")
        if device is not None and (
            not isinstance(device, str) or not device.strip()
        ):
            raise ValueError(f"任务 {task_id} 的 device 必须是非空字符串")

        priority = raw_task.get("priority", DEFAULT_PRIORITY)
        if (
            isinstance(priority, bool)
            or not isinstance(priority, int)
            or not 1 <= priority <= 5
        ):
            raise ValueError(f"任务 {task_id} 的 priority 必须是 1~5 的整数")

        parsed_tasks.append(
            {
                "task_id": task_id,
                "action": action,
                "parameters": parameters,
                "message": str(raw_task.get("message") or f"已生成任务：{action}"),
                "device": device,
                "depends_on": depends_on,
                "priority": priority,
            }
        )

    tasks: list[TaskResult] = []
    for parsed in parsed_tasks:
        task_id = parsed["task_id"]
        depends_on: list[str] = []
        for dependency in parsed["depends_on"]:
            if (
                not isinstance(dependency, str)
                or not _is_uuid(dependency)
                or dependency not in seen_task_ids
            ):
                raise ValueError(
                    f"任务 {task_id} 依赖的 task_id 不存在于同一份计划中："
                    f"{dependency!r}"
                )
            depends_on.append(dependency)

        task: TaskResult = {
            "task_id": task_id,
            "action": parsed["action"],
            "parameters": parsed["parameters"],
            "status": "pending",
            "message": parsed["message"],
            "depends_on": depends_on,
            "priority": parsed["priority"],
        }
        if parsed["device"] is not None:
            task["device"] = parsed["device"]
        tasks.append(task)
    return tasks


def _default_planner() -> Planner:
    from llm_service import plan_tasks

    return plan_tasks


def _default_tools() -> dict[str, Tool | None]:
    from app import sim_tools

    scan_tool = getattr(sim_tools, "scan", None) or getattr(sim_tools, "scan_area", None)
    grab_tool = getattr(sim_tools, "grab", None) or getattr(sim_tools, "grab_object", None)
    tools: dict[str, Tool | None] = {
        "move_to": getattr(sim_tools, "move_to", None),
        "scan": scan_tool,
        "scan_area": getattr(sim_tools, "scan_area", None) or scan_tool,
        "grab": grab_tool,
        "grab_object": getattr(sim_tools, "grab_object", None) or grab_tool,
        "return_base": getattr(sim_tools, "return_base", None),
    }
    for action in SUPPORTED_ACTIONS:
        tools.setdefault(action, getattr(sim_tools, action, None))
    return tools


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _local_time() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _entry_to_event(
    entry: TaskResult, task: TaskResult | None = None
) -> dict[str, Any]:
    metadata = task or {}
    depends_on = metadata.get("depends_on", [])
    if not isinstance(depends_on, list):
        depends_on = []
    default_device = "system" if entry.get("action") == "replan" else ""
    return {
        "type": "replan" if entry.get("action") == "replan" else "tool",
        "time": _local_time(),
        "timestamp": _utc_timestamp(),
        "task_id": entry.get("task_id", ""),
        "action": entry.get("action", ""),
        "parameters": entry.get("parameters", {}),
        "status": entry.get("status", ""),
        "message": entry.get("message", ""),
        "device": metadata.get("device") or default_device,
        "depends_on": list(depends_on),
        "priority": metadata.get("priority", DEFAULT_PRIORITY),
    }


def _emit_log(entry: TaskResult) -> None:
    log_record = {
        "timestamp": _utc_timestamp(),
        "result": entry,
    }
    line = json.dumps(log_record, ensure_ascii=False)
    print(line)
    logger.info(line)


def _notify_event(
    entry: TaskResult,
    on_event: EventCallback | None,
    task: TaskResult | None = None,
) -> None:
    if on_event is None:
        return
    try:
        on_event(_entry_to_event(entry, task))
    except Exception as error:  # 回调失败不能影响主流程
        logger.warning("on_event 回调执行失败：%s", error)


def _invoke_tool(
    tool: Tool,
    parameters: dict[str, Any],
    task_id: str,
    device: str | None = None,
) -> dict[str, Any]:
    """Call a tool as ``tool(**parameters)`` while tolerating old/new signatures."""
    kwargs = dict(parameters)
    try:
        signature = inspect.signature(tool)
    except (TypeError, ValueError):
        signature = None

    if signature is None:
        kwargs["task_id"] = task_id
    else:
        params = list(signature.parameters.values())
        has_var_keyword = any(
            param.kind is inspect.Parameter.VAR_KEYWORD for param in params
        )
        accepted = {
            param.name
            for param in params
            if param.kind
            in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
        }
        if has_var_keyword or "task_id" in accepted:
            kwargs["task_id"] = task_id
        if device is not None and (has_var_keyword or "device" in accepted):
            kwargs.setdefault("device", device)
        if not has_var_keyword:
            kwargs = {key: value for key, value in kwargs.items() if key in accepted}

    return tool(**kwargs)


def _replanning_prompt(
    instruction: str,
    execution_log: list[TaskResult],
    failed_result: TaskResult,
    completed_task_ids: set[str] | list[str] | None = None,
    remaining_tasks: list[TaskResult] | None = None,
) -> str:
    completed = sorted(completed_task_ids or [])
    remaining = remaining_tasks or []
    actions = ", ".join(SUPPORTED_ACTIONS)
    return (
        f"原始救援指令：{instruction}\n"
        "上一计划中的工具执行失败。请结合失败原因和已有执行记录重新规划，"
        "只返回尚未完成的任务，不要重复已经成功的任务。每项任务必须包含 "
        "UUID 格式的 task_id、action、parameters、status、message，规划阶段 "
        "status 为 pending。depends_on 只能引用本次新计划中的 task_id。\n"
        f"可用动作：{actions}。\n"
        f"已完成任务 ID：{json.dumps(completed, ensure_ascii=False)}\n"
        f"剩余未执行任务：{json.dumps(remaining, ensure_ascii=False)}\n"
        f"执行记录：{json.dumps(execution_log, ensure_ascii=False)}\n"
        f"失败结果：{json.dumps(failed_result, ensure_ascii=False)}"
    )


def execute_instruction(
    instruction: str,
    *,
    planner: Planner | None = None,
    tools: dict[str, Tool] | None = None,
    max_replans: int = 3,
    on_event: EventCallback | None = None,
) -> TaskResult:
    """Plan, execute, observe, and replan after failed tools.

    ``on_event`` 会在每次工具执行和每次重规划后收到实时事件，字段与
    组员 D 的前端适配层兼容。
    """
    if not isinstance(instruction, str) or not instruction.strip():
        raise ValueError("instruction 不能为空")
    if max_replans < 0:
        raise ValueError("max_replans 不能小于 0")

    planner = planner or _default_planner()
    available_tools = tools if tools is not None else _default_tools()
    execution_log: list[TaskResult] = []
    completed_task_ids: set[str] = set()
    replans = 0
    overall_status = "success"
    overall_message = "任务执行完成"

    try:
        pending = _normalize_plan(planner(instruction))
    except Exception as error:
        pending = []
        overall_status = "failed"
        overall_message = f"初始规划失败：{error}"

    if not pending and overall_status == "success":
        overall_status = "failed"
        overall_message = "规划器没有返回可执行任务"

    while pending:
        ready_indices = [
            index
            for index, candidate in enumerate(pending)
            if all(
                dependency in completed_task_ids
                for dependency in candidate.get("depends_on", [])
            )
        ]
        if not ready_indices:
            remaining_ids = [candidate["task_id"] for candidate in pending]
            overall_status = "failed"
            overall_message = (
                "任务依赖无法满足，剩余任务无法执行："
                f"{', '.join(remaining_ids)}"
            )
            break

        task_index = min(
            ready_indices,
            key=lambda index: (
                pending[index].get("priority", DEFAULT_PRIORITY),
                index,
            ),
        )
        task = pending.pop(task_index)
        action = task["action"]
        parameters = task["parameters"]
        tool = available_tools.get(action)

        if tool is None:
            tool_result = _result(
                task["task_id"], action, parameters, "failed", f"未知动作：{action}"
            )
        else:
            try:
                raw_result = _invoke_tool(
                    tool,
                    parameters,
                    task["task_id"],
                    device=task.get("device"),
                )
                if not isinstance(raw_result, dict):
                    raise TypeError("工具必须返回 JSON 对象")
                returned_status = raw_result.get("status")
                returned_parameters = raw_result.get("parameters", parameters)
                if not isinstance(returned_parameters, dict):
                    returned_parameters = parameters
                tool_result = _result(
                    raw_result.get("task_id", task["task_id"]),
                    str(raw_result.get("action") or action),
                    returned_parameters,
                    returned_status,
                    str(raw_result.get("message") or raw_result.get("reason") or ""),
                )
            except Exception as error:
                tool_result = _result(
                    task["task_id"], action, parameters, "failed", f"工具调用异常：{error}"
                )

        execution_log.append(tool_result)
        _emit_log(tool_result)
        _notify_event(tool_result, on_event, task)

        if tool_result["status"] == "success":
            completed_task_ids.add(task["task_id"])
            continue

        if replans >= max_replans:
            overall_status = "failed"
            overall_message = f"重规划次数已达上限：{tool_result['message']}"
            break

        replans += 1
        remaining_tasks = list(pending)
        replan_parameters = {
            "attempt": replans,
            "failed_task_id": tool_result["task_id"],
        }
        try:
            replanning_prompt = _replanning_prompt(
                instruction,
                execution_log,
                tool_result,
                completed_task_ids=completed_task_ids,
                remaining_tasks=remaining_tasks,
            )
            pending = _normalize_plan(planner(replanning_prompt))
            replan_result = _result(
                str(uuid.uuid4()),
                "replan",
                replan_parameters,
                "success" if pending else "failed",
                "已根据失败结果生成新计划" if pending else "重规划未返回后续任务",
            )
        except Exception as error:
            pending = []
            replan_result = _result(
                str(uuid.uuid4()),
                "replan",
                replan_parameters,
                "failed",
                f"重新规划失败：{error}",
            )

        execution_log.append(replan_result)
        _emit_log(replan_result)
        _notify_event(replan_result, on_event)
        if replan_result["status"] == "failed":
            overall_status = "failed"
            overall_message = replan_result["message"]
            break

    return _result(
        str(uuid.uuid4()),
        "execute_instruction",
        {
            "instruction": instruction,
            "execution_log": execution_log,
            "replans": replans,
            "completed_task_ids": sorted(completed_task_ids),
        },
        overall_status,
        overall_message,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    final_result = execute_instruction("去废墟拿水")
    print(json.dumps(final_result, indent=2, ensure_ascii=False))