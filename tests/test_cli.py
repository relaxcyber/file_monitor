import fnmatch

import pytest

from fim import cli


@pytest.fixture(autouse=True)
def fake_modules(monkeypatch):
    """config, logger and report are written in other branches, so the cli
    tests use small fakes that follow the same function signatures."""

    def is_ignored(rel_path, patterns):
        return any(fnmatch.fnmatch(part, p)
                   for part in rel_path.split("/") for p in patterns)

    def render(changes, fmt):
        return "\n".join(f"{fmt} {c.type.value} {c.path}" for c in changes)

    fakes = [
        (cli.config, "DEFAULT_IGNORE", []),
        (cli.config, "load_config", lambda path: {"ignore": []}),
        (cli.config, "is_ignored", is_ignored),
        (cli.logger, "setup_logger", lambda log_file, verbose: None),
        (cli.report, "render", render),
    ]
    for module, name, fake in fakes:
        monkeypatch.setattr(module, name, fake, raising=False)


@pytest.fixture
def project(tmp_path):
    """A folder with one file and a path for the baseline outside of it."""
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "a.txt").write_text("hello")
    return folder, tmp_path / "baseline.json"


def run(command, folder, baseline, *extra):
    return cli.main([command, str(folder), "--baseline", str(baseline), *extra])


def test_init_creates_baseline(project):
    folder, baseline = project
    assert run("init", folder, baseline) == 0
    assert baseline.exists()


def test_check_without_changes(project):
    folder, baseline = project
    run("init", folder, baseline)
    assert run("check", folder, baseline) == 0


def test_check_reports_changes(project, capsys):
    folder, baseline = project
    run("init", folder, baseline)
    (folder / "a.txt").write_text("changed")

    assert run("check", folder, baseline, "--format", "json") == 1
    assert "json modified a.txt" in capsys.readouterr().out


def test_check_without_baseline_is_an_error(project, capsys):
    folder, baseline = project
    assert run("check", folder, baseline) == 2
    assert "baseline not found" in capsys.readouterr().err


def test_missing_folder_is_an_error(tmp_path):
    assert run("init", tmp_path / "nope", tmp_path / "baseline.json") == 2


def test_ignore_option(project):
    folder, baseline = project
    run("init", folder, baseline, "--ignore", "*.tmp")
    (folder / "junk.tmp").write_text("x")
    assert run("check", folder, baseline, "--ignore", "*.tmp") == 0


def test_baseline_inside_folder_is_not_reported(project):
    folder, _ = project
    inside = folder / "baseline.json"
    run("init", folder, inside)
    assert run("check", folder, inside) == 0


def test_update_accepts_changes(project):
    folder, baseline = project
    run("init", folder, baseline)
    (folder / "new.txt").write_text("x")

    assert run("update", folder, baseline) == 0
    assert run("check", folder, baseline) == 0


def test_update_without_baseline_is_an_error(project):
    folder, baseline = project
    assert run("update", folder, baseline) == 2
    assert not baseline.exists()


def test_watch_passes_changes_to_output(project, monkeypatch, capsys):
    folder, baseline = project
    run("init", folder, baseline)
    (folder / "a.txt").write_text("changed")
    intervals = []

    def fake_watch(check_once, interval, on_change, max_rounds=None):
        intervals.append(interval)
        on_change(check_once())

    monkeypatch.setattr(cli.monitor, "watch", fake_watch, raising=False)

    assert run("watch", folder, baseline, "--interval", "5") == 0
    assert intervals == [5.0]
    assert "text modified a.txt" in capsys.readouterr().out


def test_watch_without_baseline_is_an_error(project):
    folder, baseline = project
    assert run("watch", folder, baseline) == 2


@pytest.mark.parametrize("value", ["0", "-1", "abc"])
def test_watch_rejects_bad_interval(project, value):
    folder, baseline = project
    with pytest.raises(SystemExit) as err:
        run("watch", folder, baseline, "--interval", value)
    assert err.value.code == 2
