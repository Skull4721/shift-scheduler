from datetime import date

from icalendar import Calendar

WEEK1, WEEK2 = "2026-12-07", "2026-12-14"


def solve(client, week, **extra):
    r = client.post("/api/solve", json={"week_start": week, **extra})
    assert r.status_code == 202, r.text
    job = client.get(f"/api/jobs/{r.json()['id']}").json()
    assert job["status"] == "done", job
    return client.get(f"/api/schedules/{job['schedule_id']}").json()


def test_health_and_meta(seeded):
    assert seeded.get("/api/health").json() == {"status": "ok"}
    meta = seeded.get("/api/meta").json()
    assert [r["code"] for r in meta["roles"]] == ["dvm", "reception", "tech"]
    assert len(seeded.get("/api/employees").json()) == 14
    assert len(seeded.get("/api/shift-templates").json()) == 3
    assert len(seeded.get("/api/coverage").json()) == 8
    assert len(seeded.get("/api/unavailability").json()) == 4
    assert len(seeded.get("/api/time-off", params={"week_start": WEEK2}).json()) == 6


def test_full_flow_solve_publish_export(seeded):
    sched = solve(seeded, WEEK1)
    assert sched["solver_status"] in ("optimal", "feasible")
    assert sched["explanation"] is None
    assert all(c["status"] != "short" for c in sched["coverage"])
    pinned = [a for a in sched["assignments"] if a["pinned"]]
    assert {(a["employee_id"], a["day"]) for a in pinned} == {(1, "2026-12-07"), (13, "2026-12-08")}
    assert len(sched["employee_stats"]) == 14

    pub = seeded.post(f"/api/schedules/{sched['id']}/publish")
    assert pub.status_code == 200 and pub.json()["state"] == "published"
    assert seeded.post(f"/api/schedules/{sched['id']}/publish").json()["state"] == "published"

    second = solve(seeded, WEEK1)
    seeded.post(f"/api/schedules/{second['id']}/publish")
    states = {s["id"]: s["state"] for s in seeded.get("/api/schedules", params={"week_start": WEEK1}).json()}
    assert states == {sched["id"]: "superseded", second["id"]: "published"}

    csv_resp = seeded.get(f"/api/schedules/{second['id']}/export.csv")
    assert csv_resp.headers["content-type"].startswith("text/csv")
    assert csv_resp.text.count("\r\n") == len(second["assignments"]) + 1

    ics = seeded.get(f"/api/schedules/{second['id']}/employees/6.ics")
    assert ics.headers["content-type"].startswith("text/calendar")
    assert 'filename="jordan-kim-2026-12-07.ics"' in ics.headers["content-disposition"]
    events = list(Calendar.from_ical(ics.text).walk("VEVENT"))
    assert len(events) == sum(1 for a in second["assignments"] if a["employee_id"] == 6)


def test_next_week_uses_published_history(seeded):
    sched = solve(seeded, WEEK1)
    seeded.post(f"/api/schedules/{sched['id']}/publish")
    # Remove the deliberate conflicts from week 2, then solve it.
    for t in seeded.get("/api/time-off", params={"week_start": WEEK2}).json():
        seeded.delete(f"/api/time-off/{t['id']}")
    for p in seeded.get("/api/pins", params={"week_start": WEEK2}).json():
        seeded.delete(f"/api/pins/{p['id']}")
    nxt = solve(seeded, WEEK2)
    assert nxt["solver_status"] in ("optimal", "feasible")
    assert "changes_from_last_week" in nxt["metrics"]


def test_infeasible_week_has_explanation_and_cannot_publish(seeded):
    pre = seeded.get(f"/api/weeks/{WEEK2}/precheck").json()
    assert not pre["ok"]
    assert pre["issues"][0]["message"].startswith("Saturday overnight needs 2 vet techs")

    sched = solve(seeded, WEEK2)
    assert sched["solver_status"] == "infeasible"
    exp = sched["explanation"]
    assert exp["conflicts"][0]["source"] == "precheck"
    assert any(c["source"] == "solver" for c in exp["conflicts"])
    assert any(c["status"] == "short" for c in sched["coverage"])
    r = seeded.post(f"/api/schedules/{sched['id']}/publish")
    assert r.status_code == 409


def test_publish_refuses_stale_schedule(seeded):
    sched = solve(seeded, WEEK1)
    a = next(a for a in sched["assignments"] if not a["pinned"])
    seeded.post("/api/time-off", json={
        "employee_id": a["employee_id"], "start_date": a["day"], "end_date": a["day"], "status": "approved",
    })
    r = seeded.post(f"/api/schedules/{sched['id']}/publish")
    assert r.status_code == 409
    assert "changed" in r.json()["detail"]["message"]


def test_pins_crud_and_validation(seeded):
    r = seeded.post("/api/pins", json={"employee_id": 6, "day": "2026-12-09", "shift_code": "NIGHT", "role": "tech"})
    assert r.status_code == 201
    # Re-pinning the same person and day replaces the old pin.
    r2 = seeded.post("/api/pins", json={"employee_id": 6, "day": "2026-12-09", "shift_code": "DAY"})
    assert r2.status_code == 201
    pins = seeded.get("/api/pins", params={"week_start": WEEK1}).json()
    assert [(p["employee_id"], p["shift_code"]) for p in pins if p["employee_id"] == 6] == [(6, "DAY")]
    assert seeded.post("/api/pins", json={"employee_id": 6, "day": "2026-12-09", "shift_code": "DAY",
                                          "role": "dvm"}).status_code == 422
    assert seeded.post("/api/pins", json={"employee_id": 999, "day": "2026-12-09",
                                          "shift_code": "DAY"}).status_code == 422
    assert seeded.post("/api/pins", json={"employee_id": 6, "day": "2026-12-09",
                                          "shift_code": "NOPE"}).status_code == 422
    assert seeded.delete(f"/api/pins/{r2.json()['id']}").status_code == 204
    assert seeded.delete(f"/api/pins/{r2.json()['id']}").status_code == 404
    assert seeded.get("/api/pins", params={"week_start": "2026-12-08"}).status_code == 422


def test_employee_and_reference_crud(client):
    bad = client.post("/api/employees", json={"name": "A", "roles": ["tech"], "min_hours": 50, "max_hours": 40})
    assert bad.status_code == 422
    assert client.post("/api/employees", json={"name": "A", "roles": ["bad role!"]}).status_code == 422
    e = client.post("/api/employees", json={"name": "Ana Diaz", "roles": ["Tech", "tech"], "max_hours": 36}).json()
    assert e["roles"] == ["tech"]
    upd = client.put(f"/api/employees/{e['id']}", json={**e, "max_hours": 30})
    assert upd.json()["max_hours"] == 30
    assert client.put("/api/employees/999", json={**e}).status_code == 404

    t = client.post("/api/shift-templates", json={"code": "DAY", "name": "Day", "start_minute": 420,
                                                   "duration_minutes": 480, "color": "#ffcc00"})
    assert t.status_code == 201
    assert client.post("/api/shift-templates", json={"code": "DAY", "name": "Dup", "start_minute": 0,
                                                      "duration_minutes": 60}).status_code == 409
    assert client.post("/api/coverage", json={"shift_code": "X", "role": "tech", "count": 1}).status_code == 422
    cov = client.post("/api/coverage", json={"shift_code": "DAY", "role": "tech", "count": 1, "weekdays": [2, 0, 0]})
    assert cov.json()["weekdays"] == [0, 2]
    assert client.post("/api/coverage", json={"shift_code": "DAY", "role": "tech", "count": 1,
                                              "weekdays": [7]}).status_code == 422

    u = client.post("/api/unavailability", json={"employee_id": e["id"], "weekday": 1,
                                                 "start_minute": 480, "end_minute": 600})
    assert u.status_code == 201
    assert client.post("/api/unavailability", json={"employee_id": e["id"], "weekday": 1, "start_minute": 600,
                                                    "end_minute": 480}).status_code == 422
    assert client.delete(f"/api/unavailability/{u.json()['id']}").status_code == 204

    to = client.post("/api/time-off", json={"employee_id": e["id"], "start_date": "2026-01-05",
                                            "end_date": "2026-01-06"})
    assert to.json()["status"] == "pending"
    assert client.patch(f"/api/time-off/{to.json()['id']}", json={"status": "approved"}).json()["status"] == "approved"
    assert client.post("/api/time-off", json={"employee_id": e["id"], "start_date": "2026-01-06",
                                              "end_date": "2026-01-05"}).status_code == 422
    assert client.post("/api/time-off", json={"employee_id": e["id"], "start_date": "2026-01-01",
                                              "end_date": "2026-06-01"}).status_code == 422
    assert client.delete(f"/api/time-off/{to.json()['id']}").status_code == 204

    # A one-person week: solve straight through the API.
    sched = solve(client, "2026-01-05")
    assert sched["solver_status"] == "optimal"
    assert len(sched["assignments"]) == 2

    assert client.delete(f"/api/coverage/{cov.json()['id']}").status_code == 204
    assert client.delete(f"/api/shift-templates/{t.json()['id']}").status_code == 204
    assert client.delete(f"/api/employees/{e['id']}").status_code == 204


def test_solve_validation_and_job_errors(client):
    assert client.post("/api/solve", json={"week_start": "2026-01-06"}).status_code == 422
    assert client.post("/api/solve", json={"week_start": "2026-01-05", "time_limit_seconds": 999}).status_code == 422
    assert client.get("/api/jobs/nope").status_code == 404
    assert client.get("/api/schedules/123").status_code == 404
    assert client.get(f"/api/weeks/{date(2026, 1, 6)}/precheck").status_code == 422


def test_failed_job_is_recorded(client, monkeypatch):
    import shift_scheduler.jobs as jobs

    def boom(*a, **k):
        raise RuntimeError("solver exploded")

    monkeypatch.setattr(jobs, "solve", boom)
    r = client.post("/api/solve", json={"week_start": "2026-01-05"})
    job = client.get(f"/api/jobs/{r.json()['id']}").json()
    assert job["status"] == "failed"
    assert "solver exploded" in job["error"]
