from llm_service import plan_tasks
import json

test_instructions = [
    "去废墟拿水",
    "扫描前方的障碍物，然后移动到坐标 (40, 40)",
    "去仓库拿医疗包，接着去坐标 (10, 10) 救人"
]

for i, instruction in enumerate(test_instructions, 1):
    print(f"\n{'='*40}")
    print(f"测试用例 {i}: {instruction}")
    print(f"{'='*40}")

    result = plan_tasks(instruction)
    print(json.dumps(result, indent=2, ensure_ascii=False))
