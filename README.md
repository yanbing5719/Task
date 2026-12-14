# 灾后救援智能体（四人协作）

自然语言救援指令 → 任务拆解 → 仿真执行 → 失败重规划 → 可视化回放。

| 模块 | 负责人 | 文件 |
| --- | --- | --- |
| 大模型与任务拆解 | 组员 A | `llm_service.py`、`test_planner.py` |
| 工具接口与仿真环境 | 组员 B | `app/sim_tools.py`、`app/schemas.py`、`tests/test_tools.py` |
| 智能体主控与重规划 | 组员 C | `agent_core.py` |
| 前端与联调 | 组员 D | `dashboard.py`、`integration/`、`tests/test_contract.py` |

## 统一数据契约

所有工具调用、任务拆解、执行结果都是同一个结构：

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "action": "move_to",
  "parameters": {"x": 10, "y": 20},
  "status": "success",
  "message": "已到达坐标 (10, 20)"
}
```

硬约束：

1. `task_id` 是 uuid 字符串。
2. `action` 只取 `move_to` / `scan` / `scan_area` / `grab` / `grab_object` / `return_base` 之一。
3. `status` 只取 `success` / `failed`；`failed` 时 `message` 必须写清失败原因，组员 C 会原样丢回大模型重规划。
4. 工具函数签名统一为 `func(**parameters) -> dict`，这样 `getattr(tools, action)(**parameters)` 就能直接调度，不会出现参数名对不上的情况。

## 本地运行

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS / Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run dashboard.py
```

页面左侧选择规划器：

- **离线模拟**（默认）：不依赖大模型，剧本化返回计划，第 1 步故意走到被障碍物阻挡的坐标，用来稳定演示「失败 → 重规划」。答辩时不会因为网络或模型抽风翻车。
- **在线 Ollama**：调用组员 A 的 `llm_service.plan_tasks`，需要能连到 Ollama 服务。

跑测试：

```bash
pytest tests -q
```

`tests/test_contract.py` 是联调契约检查，A/B/C 的代码一合并就应先跑它。

## 联调发现的问题（需要 A/B/C 处理）

1. **组员 C：仓库里提交了 `.venv/` 和 `__pycache__/`**，单个分支约 25MB，克隆会卡死。已补 `.gitignore`，请执行一次
   `git rm -r --cached .venv __pycache__ && git commit -m "chore: 移除虚拟环境"`。
2. **组员 A：`llm_service.py` 把模型和地址写死**成 `qwen3:8b` + `http://10.132.147.86:11434`，不在该局域网就跑不起来。请改成读环境变量 `OLLAMA_BASE_URL` / `OLLAMA_MODEL`，默认值保留现状。
3. **组员 A + B：坐标范围不一致。** Prompt 示例写 `(10, 20)`，`test_planner.py` 第 2 条用例写 `(50, 80)`，而 B 的 `move_to` 只接受 `0..50`，越界必定失败。要么 B 放宽范围，要么在 Prompt 里明确写出坐标上限。
4. **组员 C：缺少实时回调。** 目前只有模块级 `_emit_log` 打印到 stdout，前端拿不到实时事件，D 只能临时接管这个函数。建议 `execute_instruction` 增加参数
   `on_event: Callable[[dict], None] | None = None`，每执行一步回调一次。
5. **组员 C：规划阶段的状态语义。** `_normalize_plan` 把所有计划任务标成 `status="success"`，语义上应是 `pending`（尚未执行）。D 的界面暂时忽略该字段，但老师查 JSON 会问。
6. **组员 A：返回结构建议统一。** 现在返回裸数组，靠 C 的 `_normalize_plan` 兼容 dict/list 兜住；建议直接返回 `{"plan": [...]}`。

已规避的坑：`app/` 是包，如果 UI 入口叫 `app.py`，`from app import sim_tools` 会解析到 `app.py` 而不是包。所以入口文件命名为 `dashboard.py`。

## 分支规则

`main` 只接受 PR，不允许直接推送。

```bash
git checkout -b feat/d-frontend      # A: feat/a-planner  B: feat/b-tools  C: feat/c-agent
git add .
git commit -m "feat: 前端可视化与联调适配层"
git push -u origin feat/d-frontend
```

合并人的检查顺序：先跑 `pytest tests -q`，再看 `dashboard.py` 能否跑通一次「失败 → 重规划 → 成功」的完整流程，最后才点合并。
