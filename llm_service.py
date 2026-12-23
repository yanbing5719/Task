import os
import json
import uuid
import re
from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate

# 环境变量配置
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:8b")

print(f"[llm_service] 使用模型: {OLLAMA_MODEL}, 地址: {OLLAMA_BASE_URL}")

llm = ChatOllama(
    model=OLLAMA_MODEL,
    base_url=OLLAMA_BASE_URL,
    temperature=0,
    format="json",
)

# 允许的动作与默认设备
ACTION_DEVICE_MAP = {
    "uav_search": "uav_1",
    "dispatch_ugv": "ugv_1",
    "locate_survivors": "uav_1",
    "prioritize_targets": "system",
    "plan_path": "system",
    "move_to": "ugv_1",
    "deliver_supply": "ugv_1",
    "report_result": "system",
}

def _normalize_plan(raw_data) -> dict:
    """
    将模型输出的 plan 规范化为统一结构：
    - 补齐 task_id / status / device / priority
    - 将 T1/T2 这类短 ID 映射为 UUID，并重写 depends_on
    """
    if isinstance(raw_data, dict) and "plan" in raw_data:
        tasks_data = raw_data["plan"]
    elif isinstance(raw_data, list):
        tasks_data = raw_data
    elif isinstance(raw_data, dict):
        tasks_data = [raw_data]
    else:
        tasks_data = []

    # 1. 先建立短 ID -> UUID 的映射
    short_id_map = {}
    for task in tasks_data:
        if not isinstance(task, dict):
            continue
        short_id = task.get("task_id")
        if short_id and isinstance(short_id, str) and len(short_id) <= 6:
            short_id_map[short_id] = str(uuid.uuid4())

    # 2. 逐条规范化
    normalized_tasks = []
    for task in tasks_data:
        if not isinstance(task, dict):
            continue

        action = task.get("action", "")
        short_id = task.get("task_id")

        # task_id: 短 ID 替换为 UUID，缺失则生成
        if short_id in short_id_map:
            task_id = short_id_map[short_id]
        elif isinstance(short_id, str) and re.match(
            r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
            short_id,
        ):
            task_id = short_id
        else:
            task_id = str(uuid.uuid4())

        # depends_on 短 ID 重写为 UUID
        depends_on = task.get("depends_on", [])
        if not isinstance(depends_on, list):
            depends_on = []
        new_depends_on = []
        for dep in depends_on:
            if dep in short_id_map:
                new_depends_on.append(short_id_map[dep])
            elif isinstance(dep, str):
                new_depends_on.append(dep)

        # status 规划阶段强制 pending
        status = task.get("status", "pending")
        if status != "pending":
            status = "pending"

        # device / priority 默认值
        device = task.get("device") or ACTION_DEVICE_MAP.get(action, "system")
        priority = task.get("priority", 3)
        try:
            priority = int(priority)
            if not (1 <= priority <= 5):
                priority = 3
        except Exception:
            priority = 3

        # parameters 保证是 dict
        parameters = task.get("parameters", {})
        if not isinstance(parameters, dict):
            parameters = {}

        normalized_task = {
            "task_id": task_id,
            "action": action,
            "parameters": parameters,
            "status": status,
            "message": task.get("message", ""),
            "device": device,
            "depends_on": new_depends_on,
            "priority": priority,
        }
        normalized_tasks.append(normalized_task)

    return {"plan": normalized_tasks}


def plan_tasks(natural_language_instruction: str) -> dict:
    """
    接收自然语言救援指令，生成带设备、依赖、优先级的结构化任务计划。
    """
    system_prompt = """你是一个地震灾后无人化救援系统的任务规划专家。
场景：地震导致居民区建筑倒塌，疑似有两名人员被困，请组织无人设备开展搜救，并向被困人员递送急救物资。

请把用户指令拆解为一系列结构化任务，严格输出 JSON 对象：
{{
  "plan": [
    {{
      "task_id": "T1",
      "action": "动作名",
      "parameters": {{}},
      "status": "pending",
      "message": "任务说明",
      "device": "uav_1 | ugv_1 | system",
      "depends_on": [],
      "priority": 1
    }}
  ]
}}

可用动作、设备、参数与依赖示例：
1. uav_search | uav_1 | {"area":"residential_zone","radius":40} | [] | 调度无人机区域搜索
2. dispatch_ugv | ugv_1 | {"supplies":["medical_kit","water"]} | [] | 无人车装载物资待命
3. locate_survivors | uav_1 | {} | ["T1"] | 识别定位被困人员
4. prioritize_targets | system | {} | ["T3"] | 确定救援目标和优先级
5. plan_path | system | {"targets":"priority_order"} | ["T2","T4"] | 规划无人车避障路径
6. move_to | ugv_1 | {"x":68,"y":72} | ["T5"] | 无人车前往最高优先级目标区域
7. deliver_supply | ugv_1 | {"target":"priority_order","supplies":["medical_kit","water"]} | ["T6"] | 执行物资递送
8. report_result | system | {} | ["T7"] | 回传结果并判定任务完成

硬约束：
- task_id 可用 T1/T2 这种短 ID，系统会自动转 UUID。
- depends_on 中必须使用对应的短 ID，例如 ["T1"]。
- device 只能是 uav_1 / ugv_1 / system。
- move_to 的 parameters 必须包含 x、y 两个 0~100 的整数坐标。
- priority 为 1~5 的整数，1 最高。
- status 一律为 pending。
- 只输出 JSON，不要输出解释文字。

用户指令：{instruction}
"""

    prompt = ChatPromptTemplate.from_messages([
        ("system", system_prompt),
        ("human", "{instruction}"),
    ])
    chain = prompt | llm
    response = chain.invoke({"instruction": natural_language_instruction})

    try:
        data = json.loads(response.content)
        return _normalize_plan(data)
    except json.JSONDecodeError:
        print("[llm_service] 模型输出不是合法 JSON，原始输出：", response.content)
        return {"plan": []}


if __name__ == "__main__":
    result = plan_tasks(
        "地震导致某居民区建筑物倒塌，疑似有两名人员被困，请组织无人设备开展搜救，并向被困人员递送急救物资。"
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
