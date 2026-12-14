import app.sim_tools as sim

def test_move_to_success(monkeypatch):
    monkeypatch.setattr(sim, "SIM_FAIL_RATE", 0.0)
    r = sim.move_to(10, 20)
    assert r["status"] == "success"
    assert r["parameters"] == {"x": 10, "y": 20}

def test_move_to_blocked():
    r = sim.move_to(99, 99)
    assert r["status"] == "failed"
    assert "障碍物" in r["message"]

def test_move_to_out_of_range(monkeypatch):
    monkeypatch.setattr(sim, "SIM_FAIL_RATE", 0.0)
    r = sim.move_to(999, 999)
    assert r["status"] == "failed"
    assert "越界" in r["message"]

def test_other_tools_success(monkeypatch):
    monkeypatch.setattr(sim, "SIM_FAIL_RATE", 0.0)
    for fn in (sim.scan_area, sim.grab_object, sim.return_base):
        assert fn()["status"] == "success"

def test_random_fail_rate(monkeypatch):
    monkeypatch.setattr(sim, "SIM_FAIL_RATE", 1.0)
    assert sim.scan_area()["status"] == "failed"
