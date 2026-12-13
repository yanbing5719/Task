import json
import uuid
from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate

# 初始化本地的 qwen3 模型
llm = ChatOllama(model="qwen3:8b", 
                base_url="http://10.132.147.86:11434",
                 temperature=0, 
                 format="json") 

def plan_tasks(natural_language_instruction: str):
    """
    接收自然语言指令，拆解为符合统一 JSON 格式的子任务列表
    """
    system_prompt = """你是一个救援机器人的任务规划专家。
请将用户的自然语言指令，拆解为一系列结构化的动作。
你必须严格遵守以下 JSON 数组格式输出，不要输出任何其他解释性文字：
[
  {{
    "task_id": "随机生成一个uuid字符串",
    "action": "动作名称，例如 move_to, grab, scan",
    "parameters": {{"参数键": "参数值"}},
    "status": "pending",
    "message": "动作的详细描述"
  }}
]

可用的动作和参数示例：
- move_to: {{"x": 10, "y": 20}} 移动坐标
- grab: {{"item": "水"}} 拿取物品
- scan: {{}} 扫描环境

用户的指令是：{instruction}
"""
    
    prompt = ChatPromptTemplate.from_messages([
        ("system", system_prompt),
        ("human", "{instruction}")
    ])
    
    chain = prompt | llm
    
    # 调用模型
    response = chain.invoke({"instruction": natural_language_instruction})
    
    try:
        # 解析模型返回的 JSON
        tasks_data = json.loads(response.content)
        
        # 兼容性处理
        if isinstance(tasks_data, dict):
            for key in ["tasks", "actions", "plan", "data"]:
                if key in tasks_data:
                    tasks_data = tasks_data[key]
                    break
            else:
                tasks_data = [tasks_data]
        
        tasks = []
        for task in tasks_data:
            if isinstance(task, dict):
                if "task_id" not in task or not task["task_id"]:
                    task["task_id"] = str(uuid.uuid4())
                if "status" not in task:
                    task["status"] = "pending"
                tasks.append(task)
        return tasks
    except json.JSONDecodeError:
        print("模型没有输出合法的 JSON。原始输出：", response.content)
        return []

if __name__ == "__main__":
    # 简单测试
    result = plan_tasks("去废墟拿水")
    print(json.dumps(result, indent=2, ensure_ascii=False))