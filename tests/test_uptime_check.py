"""scripts/uptime_check.py: what counts as up, retries, and the report."""

import json

from scripts.uptime_check import MAX_ENGINE_ERRORS, Answer, main, markdown, run

HEALTH = {
    "status": "ok",
    "version": "0.4.0",
    "commit": "fc71c31",
    "errors_last_hour": {"engine": 0, "apps": 2},
}


def site(overrides=None):
    pages = {
        "https://e.test/health": Answer(200, json.dumps(HEALTH), 0.2),
        "https://w.test/health": Answer(200, "ok", 0.1),
        "https://w.test/": Answer(200, '<html><div id="root"></div></html>', 0.1),
        "https://w.test/downloads/clr-desktop-agent.py": Answer(200, "# clr-desktop-agent.py", 0.1),
    }
    pages.update(overrides or {})
    calls = []

    def get(url):
        calls.append(url)
        answer = pages[url]
        return answer.pop(0) if isinstance(answer, list) else answer

    return get, calls


def check(get):
    return run("https://e.test", "https://w.test/", get=get, sleep=lambda s: None)


def test_everything_up():
    get, calls = site()
    results = check(get)
    assert all(r.ok for r in results)
    assert len(calls) == 4
    assert "commit fc71c31" in results[0].detail
    assert "0 engine and 2 app errors" in results[0].detail


def test_a_slow_start_is_retried_before_it_counts():
    get, calls = site(
        {"https://w.test/health": [Answer(0, "timed out", 15), Answer(200, "ok", 0.3)]}
    )
    results = check(get)
    assert all(r.ok for r in results)
    assert calls.count("https://w.test/health") == 2


def test_down_after_three_tries():
    get, calls = site({"https://e.test/health": Answer(502, "", 0.1)})
    [engine, *rest] = check(get)
    assert not engine.ok and engine.detail == "answered 502"
    assert calls.count("https://e.test/health") == 3
    assert all(r.ok for r in rest)


def test_too_many_engine_errors_is_an_alarm_but_app_reports_are_not():
    busy = {**HEALTH, "errors_last_hour": {"engine": MAX_ENGINE_ERRORS + 1, "apps": 0}}
    get, _ = site({"https://e.test/health": Answer(200, json.dumps(busy), 0.1)})
    assert not check(get)[0].ok
    noisy = {**HEALTH, "errors_last_hour": {"engine": 0, "apps": 500}}
    get, _ = site({"https://e.test/health": Answer(200, json.dumps(noisy), 0.1)})
    assert check(get)[0].ok


def test_a_page_that_is_not_the_app_is_down():
    get, _ = site({"https://w.test/": Answer(200, "<html>Application not found</html>", 0.1)})
    assert not check(get)[2].ok


def test_markdown_report():
    get, _ = site({"https://e.test/health": Answer(502, "", 0.1)})
    table = markdown(check(get))
    assert "| [Engine](https://e.test/health) | **no** | answered 502 |" in table
    assert "| [Web app](https://w.test/) | yes |" in table


def test_main_exit_code(monkeypatch, capsys):
    import scripts.uptime_check as uc

    get, _ = site()
    monkeypatch.setattr(uc, "fetch", get)
    monkeypatch.setattr(uc, "sleep", lambda s: None)
    assert main(["--engine", "https://e.test", "--web", "https://w.test"]) == 0
    assert "up    Engine" in capsys.readouterr().out
    down, _ = site({"https://w.test/": Answer(503, "", 0.1)})
    monkeypatch.setattr(uc, "fetch", down)
    assert main(["--engine", "https://e.test", "--web", "https://w.test", "--markdown"]) == 1
    assert "| **no** | answered 503 |" in capsys.readouterr().out
