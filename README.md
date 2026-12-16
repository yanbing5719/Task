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
3. `status` 分两个阶段，不要混用：
   - **规划阶段**的任务还没执行，状态是 `pending`；
   - **工具执行结果**只取 `success` / `failed`，`failed` 时 `message` 必须写清失败原因，组员 C 会原样丢回大模型重规划。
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
3. **坐标范围（组员 B 已修）**：`move_to` 已放宽到 `0..100`，并新增 `scan` / `grab` 别名、`**kwargs` 兼容额外参数。`test_planner.py` 第 2 条用例的 `(50, 80)` 现在落在范围内了；A 的 Prompt 示例仍只写到 `(10, 20)`，建议补一句坐标上限。
4. **实时回调（组员 C 已修）**：`execute_instruction` 已支持 `on_event`，`integration/adapter.py` 现在优先走回调；检测不到该参数时自动退回接管 `_emit_log`，所以 C 的改动合并前后都能跑。
5. **规划状态语义（组员 C 已修）**：规划阶段任务状态为 `pending`，`tests/test_contract.py` 已同步断言；工具执行结果仍严格是 `success` / `failed`。**注意：C 的改动合进 `main` 之前，这条契约测试会红。**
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
