import json
import uuid
from unittest.mock import patch
from llm_service import plan_tasks, _normalize_plan

COMPLEX_INSTRUCTION = (
    "地震导致某居民区建筑物倒塌，疑似有两名人员被困，请组织无人设备开展搜救，并向被困人员递送急救物资。"
)

# 固定模拟模型输出，保证测试不依赖 Ollama、不抽风
MOCK_MODEL_OUTPUT = {
    "plan": [
        {
            "task_id": "T1",
            "action": "uav_search",
            "parameters": {"area": "residential_zone", "radius": 40},
            "status": "pending",
            "message": "调度无人机对居民区开展区域搜索",
            "device": "uav_1",
            "depends_on": [],
            "priority": 1,
        },
        {
            "task_id": "T2",
            "action": "dispatch_ugv",
            "parameters": {"supplies": ["medical_kit", "water"]},
            "status": "pending",
            "message": "无人车装载物资待命",
            "device": "ugv_1",
            "depends_on": [],
            "priority": 2,
        },
        {
            "task_id": "T3",
            "action": "locate_survivors",
            "parameters": {},
            "status": "pending",
            "message": "识别定位被困人员",
            "device": "uav_1",
            "depends_on": ["T1"],
            "priority": 1,
        },
        {
            "task_id": "T4",
            "action": "prioritize_targets",
            "parameters": {},
            "status": "pending",
            "message": "确定救援目标和优先级",
            "device": "system",
            "depends_on": ["T3"],
            "priority": 2,
        },
        {
            "task_id": "T5",
            "action": "plan_path",
            "parameters": {"targets": "priority_order"},
            "status": "pending",
            "message": "规划无人车避障路径",
            "device": "system",
            "depends_on": ["T2", "T4"],
            "priority": 2,
        },
        {
            "task_id": "T6",
            "action": "move_to",
            "parameters": {"target": "priority_order"},
            "status": "pending",
            "message": "无人车按路径行驶",
            "device": "ugv_1",
            "depends_on": ["T5"],
            "priority": 3,
        },
        {
            "task_id": "T7",
            "action": "deliver_supply",
            "parameters": {
                "target": "priority_order",
                "supplies": ["medical_kit", "water"],
            },
            "status": "pending",
            "message": "执行物资递送",
            "device": "ugv_1",
            "depends_on": ["T6"],
            "priority": 3,
        },
        {
            "task_id": "T8",
            "action": "report_result",
            "parameters": {},
            "status": "pending",
            "message": "回传结果并判定任务完成",
            "device": "system",
            "depends_on": ["T7"],
            "priority": 4,
        },
    ]
}


def test_normalize_short_ids():
    result = _normalize_plan(MOCK_MODEL_OUTPUT)
    plan = result["plan"]

    expected_actions = [
        "uav_search",
        "dispatch_ugv",
        "locate_survivors",
        "prioritize_targets",
        "plan_path",
        "move_to",
        "deliver_supply",
        "report_result",
    ]
    actual_actions = [t["action"] for t in plan]
    assert actual_actions == expected_actions

    id_map = {t["task_id"]: t for t in plan}
    all_ids = set(id_map.keys())
    assert len(all_ids) == 8

    for t in plan:
        # UUID 校验
        uuid.UUID(t["task_id"])
        assert t["status"] == "pending"
        assert t["device"] in ("uav_1", "ugv_1", "system")
        assert 1 <= t["priority"] <= 5
        for dep in t["depends_on"]:
            assert dep in all_ids

    # 依赖关系抽查：T5 应依赖 T2 和 T4 对应的 UUID
    t5 = plan[4]
    assert len(t5["depends_on"]) == 2

    # T6 应依赖 T5
    t6 = plan[5]
    assert t6["depends_on"] == [t5["task_id"]]


def test_plan_tasks_with_mock_llm():
    class FakeResponse:
        content = json.dumps(MOCK_MODEL_OUTPUT, ensure_ascii=False)

    class FakeChain:
        def invoke(self, _):
            return FakeResponse()

    with patch("llm_service.prompt", create=True), patch("llm_service.llm", create=True):
        # 直接 mock 链式调用的结果
        with patch("llm_service.ChatPromptTemplate.from_messages") as mock_prompt:
            mock_prompt.return_value.__or__.return_value = FakeChain()
            result = plan_tasks(COMPLEX_INSTRUCTION)

    assert "plan" in result
    assert len(result["plan"]) == 8
    assert [t["action"] for t in result["plan"]] == [
        "uav_search",
        "dispatch_ugv",
        "locate_survivors",
        "prioritize_targets",
        "plan_path",
        "move_to",
        "deliver_supply",
        "report_result",
    ]


if __name__ == "__main__":
    print("=== 离线规范化测试 ===")
    res = _normalize_plan(MOCK_MODEL_OUTPUT)
    print(json.dumps(res, indent=2, ensure_ascii=False))

    print("\n=== 运行 pytest ===")
    test_normalize_short_ids()
    test_plan_tasks_with_mock_llm()
    print("所有断言通过！")
