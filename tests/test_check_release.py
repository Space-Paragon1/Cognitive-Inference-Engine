"""scripts/check_release.py: one version everywhere, and a changelog entry for it."""

import json
import shutil

import pytest

from scripts.check_release import ROOT, changelog_section, main, problems

FILES = [
    "pyproject.toml",
    "engine/api/app.py",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/ios/App/App.xcodeproj/project.pbxproj",
    "CHANGELOG.md",
]


@pytest.fixture
def repo(tmp_path):
    for f in FILES:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / f, tmp_path / f)
    return tmp_path


def test_the_repository_agrees_with_itself():
    version, errors = problems()
    assert errors == []
    assert changelog_section(version)


def test_a_tag_must_match(repo):
    version, _ = problems(root=repo)
    assert problems(f"v{version}", repo)[1] == []
    assert "doesn't match" in problems("v9.9.9", repo)[1][0]


def test_one_place_out_of_step_is_named(repo):
    pkg = repo / "frontend/package.json"
    data = json.loads(pkg.read_text())
    data["version"] = "9.9.9"
    pkg.write_text(json.dumps(data))
    _, errors = problems(root=repo)
    assert errors and "frontend/package.json: 9.9.9" in errors[0]


def test_a_version_needs_its_changelog_section(repo):
    version, _ = problems(root=repo)
    log = repo / "CHANGELOG.md"
    log.write_text(log.read_text().replace(f"## [{version}]", "## [Unreleased-ish]"))
    assert "CHANGELOG.md has no" in problems(root=repo)[1][0]


def test_notes_are_the_section_only(repo):
    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [Unreleased]\n\n## [1.1.0] - 2027-01-02\n\n- New thing\n\n"
        "## [1.0.0] - 2026-12-01\n\n- Old thing\n"
    )
    assert changelog_section("1.1.0", repo) == "- New thing"
    assert changelog_section("1.0.0", repo) == "- Old thing"
    assert changelog_section("2.0.0", repo) is None


def test_main(capsys):
    version, _ = problems()
    assert main(["--tag", f"v{version}", "--notes"]) == 0
    assert capsys.readouterr().out.strip() == changelog_section(version)
    assert main(["--tag", "v0.0.0"]) == 1
