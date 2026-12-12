import time
import uuid
import random
from typing import Optional
from app.schemas import ToolResult

SIM_FAIL_RATE = 0.3
SIM_LATENCY = 1.0
BLOCKED_COORD = (99, 99)

def _make_result(task_id, action, parameters, status, message):
    return ToolResult(
        task_id=task_id or str(uuid.uuid4()),
        action=action,
        parameters=parameters,
        status=status,
        message=message,
    ).model_dump()

def _maybe_fail(task_id, action, parameters):
    if random.random() < SIM_FAIL_RATE:
        return _make_result(task_id, action, parameters, "failed", "随机故障：传感器信号丢失，请重试或改道")
    return None

def move_to(x: int, y: int, task_id: Optional[str] = None) -> dict:
    params = {"x": x, "y": y}
    time.sleep(SIM_LATENCY)
    if (x, y) == BLOCKED_COORD:
        return _make_result(task_id, "move_to", params, "failed", "障碍物阻挡：目标坐标前方有坍塌墙体，无法通行")
    if not (0 <= x <= 50 and 0 <= y <= 50):
        return _make_result(task_id, "move_to", params, "failed", f"坐标越界：({x},{y}) 超出作业范围 [0,50]")
    failed = _maybe_fail(task_id, "move_to", params)
    if failed:
        return failed
    return _make_result(task_id, "move_to", params, "success", f"已到达坐标 ({x}, {y})")

def scan_area(task_id: Optional[str] = None) -> dict:
    time.sleep(SIM_LATENCY)
    failed = _maybe_fail(task_id, "scan_area", {})
    if failed:
        return failed
    return _make_result(task_id, "scan_area", {}, "success", "扫描完成：发现 1 个目标物（疑似水瓶），1 处障碍")

def grab_object(task_id: Optional[str] = None) -> dict:
    time.sleep(SIM_LATENCY)
    failed = _maybe_fail(task_id, "grab_object", {})
    if failed:
        return failed
    return _make_result(task_id, "grab_object", {}, "success", "抓取成功：已获取目标物（水瓶）")

def return_base(task_id: Optional[str] = None) -> dict:
    time.sleep(SIM_LATENCY)
    failed = _maybe_fail(task_id, "return_base", {})
    if failed:
        return failed
    return _make_result(task_id, "return_base", {}, "success", "已安全返回基地")
