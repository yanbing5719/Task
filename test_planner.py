from llm_service import plan_tasks
import json

test_instructions = [
    "去废墟拿水",
    "扫描前方的障碍物，然后移动到坐标 (50, 80)",
    "去仓库拿医疗包，接着去坐标 (10, 10) 救人"
]

for i, instruction in enumerate(test_instructions, 1):
    print(f"\n{'='*40}")
    print(f"测试用例 {i}: {instruction}")
    print(f"{'='*40}")
    
    tasks = plan_tasks(instruction)
    
    # 打印格式化后的 JSON
    print(json.dumps(tasks, indent=2, ensure_ascii=False))