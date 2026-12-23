"""组员 D：救援智能体控制台（Streamlit 单页）。

数据流：输入救援指令 -> 组员 A 拆解任务 -> 组员 C 主控执行 -> 组员 B 仿真工具返回状态
-> 失败时组员 C 触发重规划 -> 全部过程在这里可视化。
"""

from __future__ import annotations

import json
from typing import Any

import streamlit as st

from integration.adapter import configure_sim, resolve_planner, run_instruction, summarize

EXAMPLES = [
    "地震导致某居民区建筑物倒塌，疑似有两名人员被困，请组织无人设备开展搜救，并向被困人员递送急救物资。",
    "扫描前方障碍物，然后移动到坐标 (12, 8) 取水",
    "去仓库拿医疗包，再前往坐标 (10, 10) 救人",
]

STATUS_TEXT = {"success": "成功", "failed": "失败", "running": "执行中"}

st.set_page_config(page_title="地震灾后无人化救援智能体仿真台", layout="wide")

if "instruction" not in st.session_state:
    st.session_state["instruction"] = EXAMPLES[0]


def paint_metrics(ph: Any, stats: dict[str, Any]) -> None:
    with ph.container():
        c1, c2, c3, c4, c5, c6 = st.columns(6)
        c1.metric("执行步数", stats["steps"])
        c2.metric("失败步数", stats["failures"])
        c3.metric("重规划次数", stats["replans"])
        c4.metric("已救援人员", stats.get("victims_rescued", 0))
        c5.metric("耗时（秒）", f"{stats['elapsed']:.2f}")
        c6.metric("最终状态", STATUS_TEXT.get(stats["status"], stats["status"]))


def paint_plan(ph: Any, plans: list[dict[str, Any]]) -> None:
    with ph.container():
        st.subheader("规划树（组员 A 的任务拆解）")
        if not plans:
            st.info("等待规划结果…")
            return
        for plan in plans:
            title = "初始计划" if plan["kind"] == "initial" else f"重规划 #{plan['index'] - 1}"
            with st.expander(f"{title} · {len(plan['tasks'])} 个任务", expanded=plan["kind"] == "replan"):
                st.json(plan["tasks"])


def paint_log(ph: Any, events: list[dict[str, Any]]) -> None:
    with ph.container():
        st.subheader("执行日志（组员 C 调度 · 组员 B 仿真返回）")
        rows = [
            {
                "时间": event["time"],
                "动作": event["action"],
                "参数": json.dumps(event["parameters"], ensure_ascii=False),
                "状态": "成功" if event["status"] == "success" else "失败",
                "说明": event["message"],
            }
            for event in events
            if event["type"] == "tool"
        ]
        if not rows:
            st.info("暂无执行记录")
            return
        st.dataframe(rows, width="stretch", hide_index=True)


def paint_detail(ph: Any, result: dict[str, Any]) -> None:
    with ph.container():
        st.subheader("失败与重规划链路")
        st.caption(f"规划器：{result['planner'] or '未知'}")
        if result["status"] == "success":
            st.success(result["message"])
        else:
            st.error(result["message"])

        failures = [
            event
            for event in result["events"]
            if event["type"] == "tool" and event["status"] == "failed"
        ]
        if not failures:
            st.info("本次执行没有出现工具失败，未触发重规划。")
        else:
            for event in failures:
                st.error(f"{event['time']} · {event['action']} 失败 → {event['message']}")
            for plan in [item for item in result["plans"] if item["kind"] == "replan"]:
                chain = " → ".join(task["action"] for task in plan["tasks"])
                st.info(f"重规划 #{plan['index'] - 1} 输出：{chain}")

        st.download_button(
            "下载完整执行记录（JSON）",
            data=json.dumps(result, ensure_ascii=False, indent=2),
            file_name=f"run_{result['task_id'][:8]}.json",
            mime="application/json",
        )


with st.sidebar:
    st.subheader("运行参数")
    mode = st.radio(
        "规划器",
        ["离线模拟", "在线 Ollama"],
        index=0,
        key="mode",
        help="离线模拟不依赖大模型，用来稳定演示失败后重规划；在线模式调用组员 A 的 llm_service。",
    )
    max_replans = st.slider("最大重规划次数", 0, 5, 3, key="max_replans")
    fail_rate = st.slider("工具随机失败率", 0.0, 1.0, 0.0, 0.1, key="fail_rate")
    latency = st.slider("单步仿真耗时（秒）", 0.0, 2.0, 0.4, 0.1, key="latency")
    st.caption("失败率保持 0 时，第 1 步会被障碍物阻挡，正好用来演示重规划。")

st.title("救援智能体控制台")
st.caption("组员 A 任务拆解 · 组员 B 仿真工具 · 组员 C 主控与重规划 · 组员 D 可视化联调")

example_cols = st.columns(len(EXAMPLES))
for col, text in zip(example_cols, EXAMPLES):
    if col.button(text, width="stretch", key=f"example_{text}"):
        st.session_state["instruction"] = text
        st.rerun()

instruction = st.text_input("救援指令", key="instruction")
run_clicked = st.button("开始执行", type="primary", key="run")

metrics_ph = st.empty()
plan_ph = st.empty()
log_ph = st.empty()
detail_ph = st.empty()

if run_clicked:
    if not instruction.strip():
        st.warning("请先输入救援指令")
    else:
        configure_sim(fail_rate=fail_rate, latency=latency)
        planner, planner_name, warning = resolve_planner(mode)
        if warning:
            st.warning(warning)

        live_plans: list[dict[str, Any]] = []
        live_events: list[dict[str, Any]] = []

        def on_event(event: dict[str, Any]) -> None:
            if event["type"] == "plan":
                live_plans.append(event)
            else:
                live_events.append(event)

            tools = [item for item in live_events if item["type"] == "tool"]
            paint_metrics(
                metrics_ph,
                {
                    "steps": len(tools),
                    "failures": len([item for item in tools if item["status"] == "failed"]),
                    "replans": len([item for item in live_events if item["type"] == "replan"]),
                    "elapsed": 0.0,
                    "status": "running",
                },
            )
            paint_plan(plan_ph, live_plans)
            paint_log(log_ph, live_events)

        result = run_instruction(
            instruction,
            planner=planner,
            planner_name=planner_name,
            max_replans=max_replans,
            on_event=on_event,
        )
        st.session_state["last_result"] = result

        paint_metrics(metrics_ph, summarize(result))
        paint_plan(plan_ph, result["plans"])
        paint_log(log_ph, result["events"])
        paint_detail(detail_ph, result)

elif st.session_state.get("last_result"):
    cached = st.session_state["last_result"]
    paint_metrics(metrics_ph, summarize(cached))
    paint_plan(plan_ph, cached["plans"])
    paint_log(log_ph, cached["events"])
    paint_detail(detail_ph, cached)
