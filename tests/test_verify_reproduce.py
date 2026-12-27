"""The reproduction command: what counts as a difference, and what a difference does to the exit code and the written report."""
from __future__ import annotations

import json

import numpy as np
import pytest

from aetherguard.verify import reproduce


def test_leaves_names_every_value_by_its_place_and_keeps_empty_containers():
    assert reproduce.leaves({"a": [1, {"b": None}], "c": {}, "d": []}) == {"/a/0": 1, "/a/1/b": None, "/c": {}, "/d": []}


def test_the_last_digits_may_differ_and_nothing_else():
    committed = {"n": 3, "auc": 0.75, "zero": 0.0, "ok": True, "name": "x"}
    same = reproduce.compare(committed, {**committed, "auc": 0.75 * (1 + 1e-12)})
    assert same["differ"] == [] and same["numbers"] == 3 and 0 < same["largest_difference"] < 1e-11
    for place, value in (("auc", 0.7500001), ("zero", 1e-6), ("ok", False), ("ok", 1), ("name", "y"), ("n", None)):
        assert reproduce.compare(committed, {**committed, place: value})["differ"] == [f"/{place}"], (place, value)


def test_a_value_only_one_side_has_is_a_difference():
    assert reproduce.compare({"a": 1, "rows": [1, 2]}, {"b": 1, "rows": [1]})["differ"] == ["/a", "/b", "/rows/1"]


def test_numpy_values_and_nan_are_compared_as_they_are_written():
    computed = {"a": np.float64(0.5), "b": np.array([1, 2]), "c": float("nan")}
    assert reproduce.compare({"a": 0.5, "b": [1, 2], "c": None}, computed)["differ"] == []


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "reports").mkdir()
    study = tmp_path / "reports" / "study.json"
    study.write_text('{"auc": 0.75}', encoding="utf-8")
    monkeypatch.setattr(reproduce, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(reproduce, "STUDIES", {"study": lambda: {study: {"auc": 0.75}}})
    return tmp_path


def result(repo) -> dict:
    return json.loads((repo / "reports" / "phase13_reproduction.json").read_text(encoding="utf-8"))


def test_the_command_writes_what_it_compared_and_leaves_the_committed_report_alone(repo):
    before = (repo / "reports" / "study.json").read_bytes()
    assert reproduce.main([]) == 0
    assert result(repo)["reports"] == [{"study": "study", "file": "reports/study.json", "numbers": 1, "largest_difference": 0.0, "differ": []}]
    assert "| study | `reports/study.json` | 1 | 0.0e+00 | 0 |" in (repo / "reports" / "phase13_reproduction.md").read_text(encoding="utf-8")
    assert (repo / "reports" / "study.json").read_bytes() == before


def test_a_difference_exits_1_and_names_its_place(repo, monkeypatch, capsys):
    monkeypatch.setattr(reproduce, "STUDIES", {"study": lambda: {repo / "reports" / "study.json": {"auc": 0.76}}})
    assert reproduce.main([]) == 1
    assert result(repo)["reports"][0]["differ"] == ["/auc"] and "/auc" in capsys.readouterr().out


@pytest.fixture
def stored(repo, monkeypatch):
    """Stored scores of seeds 0 and 1, and a fit that gives the same scores in the folder it is told to use."""
    scores = {"month__pooled": np.array([0.1, 0.2]), "trees__pooled": np.array([7])}
    folder = repo / "study"
    folder.mkdir()
    for seed in (0, 1):
        np.savez(folder / f"scores_seed{seed}.npz", **scores)

    def fit(seed, say, folder):
        np.savez(folder / "fitted.npz", **{**scores, "month__pooled": scores["month__pooled"] + fit.shift})
        return folder / "fitted.npz"

    fit.shift = 0.0
    monkeypatch.setattr(reproduce.rd, "output_dir", lambda: folder)
    monkeypatch.setattr(reproduce.rd, "fit_seed", fit)
    return fit


def test_seeds_trained_again_are_kept_beside_the_reports_and_each_other(repo, stored):
    assert reproduce.main([]) == 0
    assert reproduce.main(["--fit-seed", "1"]) == 0
    assert reproduce.main(["--fit-seed", "0"]) == 0
    written = result(repo)
    assert written["refits"] == [{"seed": s, "scores": 2, "largest_difference": 0.0} for s in (0, 1)]
    assert len(written["reports"]) == 1


def test_a_seed_that_trains_to_other_scores_exits_1(repo, stored):
    stored.shift = 1e-3
    assert reproduce.main(["--fit-seed", "0"]) == 1
    assert result(repo)["refits"][0]["largest_difference"] == pytest.approx(1e-3)
