import os
import json
import uuid
from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate

# ============================
# 1. 从环境变量读取配置
#    本地单测默认走 localhost，联调时由组员C设置 OLLAMA_BASE_URL
# ============================
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:8b")

print(f"[llm_service] 使用模型: {OLLAMA_MODEL}, 地址: {OLLAMA_BASE_URL}")

llm = ChatOllama(
    model=OLLAMA_MODEL,
    base_url=OLLAMA_BASE_URL,
    temperature=0,
    format="json",
)

def plan_tasks(natural_language_instruction: str) -> dict:
    """
    接收自然语言指令，拆解为符合统一 JSON 格式的子任务列表。
    返回结构统一为 {"plan": [...]}。
    """
    system_prompt = """你是一个灾后救援机器人的任务规划专家。
请将用户的自然语言指令，拆解为一系列结构化的动作。
你必须严格输出一个 JSON 对象，格式如下：
{{
  "plan": [
    {{
      "task_id": "随机生成一个uuid字符串",
      "action": "动作名称",
      "parameters": {{"参数键": "参数值"}},
      "status": "pending",
      "message": "动作的详细描述"
    }}
  ]
}}

硬约束：
1. 坐标 x 和 y 必须在 0 到 50 之间（包含 0 和 50），绝不允许超过 50。
2. action 只能取以下值之一：
   - move_to: {{"x": 10, "y": 20}}
   - scan: {{}}
   - scan_area: {{"x": 10, "y": 20, "radius": 5}}
   - grab: {{"item": "水"}}
   - grab_object: {{"item": "水"}}
   - return_base: {{}}
3. status 一律为 "pending"，不要输出 "success" 或 "failed"。
4. 不要输出任何 JSON 以外的解释文字。

用户的指令是：{instruction}
"""

    prompt = ChatPromptTemplate.from_messages([
        ("system", system_prompt),
        ("human", "{instruction}")
    ])

    chain = prompt | llm
    response = chain.invoke({"instruction": natural_language_instruction})

    try:
        data = json.loads(response.content)

        # 兼容多种返回结构
        if isinstance(data, dict) and "plan" in data:
            tasks_data = data["plan"]
        elif isinstance(data, list):
            tasks_data = data
        elif isinstance(data, dict):
            tasks_data = [data]
        else:
            tasks_data = []

        tasks = []
        for task in tasks_data:
            if not isinstance(task, dict):
                continue

            if "task_id" not in task or not task["task_id"]:
                task["task_id"] = str(uuid.uuid4())

            # 规划阶段语义统一为 pending
            if task.get("status") == "success":
                task["status"] = "pending"
            if "status" not in task or task["status"] not in ("pending", "success", "failed"):
                task["status"] = "pending"

            tasks.append(task)

        return {"plan": tasks}

    except json.JSONDecodeError:
        print("[llm_service] 模型输出不是合法 JSON，原始输出：", response.content)
        return {"plan": []}


if __name__ == "__main__":
    result = plan_tasks("去废墟拿水")
    print(json.dumps(result, indent=2, ensure_ascii=False))
