import time
import uuid
import random
import copy
from typing import Optional, Any

from app.schemas import ToolResult

# ========== 全局仿真开关 ==========
SIM_FAIL_RATE = 0.3
SIM_LATENCY = 1.0
BLOCKED_COORD = (99, 99)


# ========== 内部世界状态（不要直接暴露，统一走 get_world_snapshot） ==========
_WORLD_STATE = {}


def _initial_world() -> dict:
    return {
        "width": 100,
        "height": 100,
        "base": {"x": 0, "y": 0, "name": "救援基地"},
        "roads": [
            [[0, 0], [30, 10], [50, 60]],
            [[50, 60], [80, 70]],
        ],
        "obstacles": [
            {"x": 30, "y": 35, "w": 20, "h": 15, "label": "倒塌居民楼A"},
            {"x": 45, "y": 10, "w": 10, "h": 40, "label": "西侧主干道阻断"},
        ],
        "supplies": [
            {"id": "depot_1", "x": 5, "y": 5, "items": ["medical_kit", "water"]},
        ],
        "victims": [
            {"id": "victim_1", "x": 68, "y": 72, "severity": "critical", "status": "unknown", "priority": 1},
            {"id": "victim_2", "x": 75, "y": 25, "severity": "serious", "status": "unknown", "priority": 2},
        ],
        "devices": [
            {"id": "uav_1", "type": "uav", "x": 0, "y": 0, "status": "idle"},
            {"id": "ugv_1", "type": "ugv", "x": 0, "y": 0, "status": "idle"},
        ],
        "paths": {
            "uav_1": [[0, 0]],
            "ugv_1": [[0, 0]],
        },
    }


def reset_simulation(scenario: str = "earthquake_residential") -> dict:
    """重置仿真世界到初始状态。返回 snapshot 方便调用方立即用。"""
    global _WORLD_STATE
    _WORLD_STATE = _initial_world()
    return get_world_snapshot()


def get_world_snapshot() -> dict:
    """返回当前世界的深拷贝（禁止直接返回内部 dict）。"""
    global _WORLD_STATE
    if not _WORLD_STATE:
        _WORLD_STATE = _initial_world()
    return copy.deepcopy(_WORLD_STATE)


# ========== 工具结果构造 ==========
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


def _get_device(device_id: Optional[str] = None) -> Optional[dict]:
    """默认取第一台设备（ugv_1）用于更新状态；真实项目可由 task_id 映射设备"""
    global _WORLD_STATE
    if not _WORLD_STATE:
        _WORLD_STATE = _initial_world()
    devices = _WORLD_STATE.get("devices", [])
    if not devices:
        return None
    if device_id:
        for d in devices:
            if d["id"] == device_id:
                return d
    return devices[0]


def _append_path(device_id: str, x: int, y: int):
    global _WORLD_STATE
    paths = _WORLD_STATE.setdefault("paths", {})
    paths.setdefault(device_id, [[0, 0]])
    paths[device_id].append([x, y])


# ========== 四个核心工具函数 ==========

def move_to(x: int, y: int, task_id: Optional[str] = None, **kwargs) -> dict:
    params = {"x": x, "y": y}
    time.sleep(SIM_LATENCY)

    if (x, y) == BLOCKED_COORD:
        dev = _get_device()
        if dev:
            dev["status"] = "blocked"
        return _make_result(task_id, "move_to", params, "failed", "障碍物阻挡：目标坐标前方有坍塌墙体，无法通行")

    if not (0 <= x <= 100 and 0 <= y <= 100):
        return _make_result(task_id, "move_to", params, "failed", f"坐标越界：({x},{y}) 超出作业范围 [0,100]")

    failed = _maybe_fail(task_id, "move_to", params)
    if failed:
        return failed

    # 成功：更新设备位置、状态、路径
    dev = _get_device()
    if dev:
        dev["x"] = x
        dev["y"] = y
        dev["status"] = "working"
        _append_path(dev["id"], x, y)

    return _make_result(task_id, "move_to", params, "success", f"已到达坐标 ({x}, {y})")


def scan_area(task_id: Optional[str] = None, **kwargs) -> dict:
    time.sleep(SIM_LATENCY)
    failed = _maybe_fail(task_id, "scan_area", {})
    if failed:
        return failed

    # 扫描后把 unknown 的被困人员标记为 located
    for v in _WORLD_STATE.get("victims", []):
        if v.get("status") == "unknown":
            v["status"] = "located"

    return _make_result(task_id, "scan_area", {}, "success", "扫描完成：发现 2 名被困人员，1 处障碍")


def grab_object(task_id: Optional[str] = None, **kwargs) -> dict:
    time.sleep(SIM_LATENCY)
    failed = _maybe_fail(task_id, "grab_object", {})
    if failed:
        return failed

    # 抓取后把最近的一个 located 受害者标为 rescued（简化逻辑）
    dev = _get_device()
    for v in _WORLD_STATE.get("victims", []):
        if v.get("status") == "located":
            v["status"] = "rescued"
            break
    if dev:
        dev["status"] = "working"

    return _make_result(task_id, "grab_object", {}, "success", "抓取成功：已获取目标物（水瓶）")


def return_base(task_id: Optional[str] = None, **kwargs) -> dict:
    time.sleep(SIM_LATENCY)
    failed = _maybe_fail(task_id, "return_base", {})
    if failed:
        return failed

    dev = _get_device()
    if dev:
        dev["x"] = 0
        dev["y"] = 0
        dev["status"] = "idle"
        _append_path(dev["id"], 0, 0)

    return _make_result(task_id, "return_base", {}, "success", "已安全返回基地")


# ========== 别名兼容 ==========
def scan(task_id: Optional[str] = None, **kwargs) -> dict:
    return scan_area(task_id, **kwargs)


def grab(task_id: Optional[str] = None, **kwargs) -> dict:
    return grab_object(task_id, **kwargs)


# 初始化一次，保证 get_world_snapshot 随时可用
_WORLD_STATE = _initial_world()
