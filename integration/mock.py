"""离线演示规划器。

不依赖大模型，专门用来稳定复现「工具失败 → 重新规划」这条链路：
第一次规划故意走 (99, 99)，组员 B 的仿真会判为障碍物阻挡，从而触发组员 C 的重规划。
"""

from __future__ import annotations

import uuid
from typing import Any

DEMO_PLANS: list[list[dict[str, Any]]] = [
    # 初始计划：直穿废墟中心，move_to(99, 99) 会被组员 B 判为障碍物阻挡
    [
        {"action": "move_to", "parameters": {"x": 99, "y": 99}, "message": "直穿废墟中心前往水源"},
        {"action": "scan", "parameters": {}, "message": "扫描周边环境"},
        {"action": "grab", "parameters": {"item": "水"}, "message": "抓取饮用水"},
        {"action": "return_base", "parameters": {}, "message": "返回基地"},
    ],
    # 重规划：改走东侧通道
    [
        {"action": "move_to", "parameters": {"x": 12, "y": 8}, "message": "改走废墟东侧通道"},
        {"action": "grab", "parameters": {"item": "水"}, "message": "抓取饮用水"},
        {"action": "return_base", "parameters": {}, "message": "返回基地"},
    ],
    # 二次重规划：只剩返航
    [
        {"action": "return_base", "parameters": {}, "message": "剩余任务：返回基地"},
    ],
]


class MockPlanner:
    """按预设剧本返回计划，调用次数决定返回第几份。"""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, prompt: str) -> list[dict[str, Any]]:
        index = min(self.calls, len(DEMO_PLANS) - 1)
        self.calls += 1
        return [
            {
                "task_id": str(uuid.uuid4()),
                "action": task["action"],
                "parameters": dict(task["parameters"]),
                "status": "pending",
                "message": task["message"],
            }
            for task in DEMO_PLANS[index]
        ]
