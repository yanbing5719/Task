"""组员 D 的界面冒烟测试：确认控制台能渲染，并能跑通一次「失败 → 重规划」。"""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "dashboard.py")


def test_dashboard_renders_without_error():
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception


def test_dashboard_runs_replan_flow():
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    at.slider(key="latency").set_value(0.0)
    at.run()
    at.button(key="run").click().run()

    assert not at.exception
    result = at.session_state["last_result"]
    assert result["status"] == "success"
    assert result["replans"] == 1
    assert [plan["kind"] for plan in result["plans"]] == ["initial", "replan"]
