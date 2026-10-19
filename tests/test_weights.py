"""Weight tuning: the grid, the choice with its tie rule, and leave-one-CV-out."""
import pytest

from evaluation import weights as W

GRID = W.simplex_grid()


def idx(s, d, t):
    return next(i for i, w in enumerate(GRID) if (w["skills"], w["description"], w["title"]) == (s, d, t))


def test_grid_covers_the_simplex():
    assert len(GRID) == 66
    assert all(abs(sum(w.values()) - 1) < 1e-9 and min(w.values()) >= 0 for w in GRID)
    assert len({W.key(w) for w in GRID}) == 66
    assert {"skills": 0.5, "description": 0.3, "title": 0.2} in GRID
    assert len(W.simplex_grid(0.5)) == 6


def test_grid_rejects_a_step_that_does_not_divide_one():
    with pytest.raises(ValueError):
        W.simplex_grid(0.3)


def flat(value=0.5):
    return {i: {"a": value, "b": value, "c": value} for i in range(len(GRID))}


def test_ties_keep_the_hand_set_weights():
    assert GRID[W.choose(GRID, flat(), ["a", "b", "c"])] == {"skills": 0.5, "description": 0.3, "title": 0.2}


def test_choice_follows_the_mean_score():
    table = flat()
    table[idx(0.8, 0.2, 0.0)] = {"a": 0.9, "b": 0.9, "c": 0.1}
    assert W.choose(GRID, table, ["a", "b", "c"]) == idx(0.8, 0.2, 0.0)


def test_leave_one_out_never_uses_the_held_out_cv():
    table = flat()
    # Weights that are excellent on "a" only: chosen for b and c (a is in their
    # training CVs), never for a itself, whose training CVs see nothing special.
    table[idx(0.0, 0.0, 1.0)] = {"a": 1.0, "b": 0.5, "c": 0.5}
    folds = W.leave_one_out(GRID, table, ["a", "b", "c"])
    assert folds["b"] == folds["c"] == idx(0.0, 0.0, 1.0)
    assert GRID[folds["a"]] == {"skills": 0.5, "description": 0.3, "title": 0.2}


def test_tune_reports_in_sample_held_out_and_stability():
    table = flat()
    table[idx(0.0, 0.0, 1.0)] = {"a": 1.0, "b": 0.5, "c": 0.5}
    out = W.tune(GRID, table, ["a", "b", "c"])
    assert out["best_all"]["weights"] == {"skills": 0.0, "description": 0.0, "title": 1.0}
    assert out["best_all"]["in_sample"] == pytest.approx(2 / 3)
    assert out["prior"]["rank"] == 2 and out["prior"]["in_sample"] == 0.5
    # held out: a gets the prior (0.5), b and c get title-only (0.5 each)
    assert out["held_out"]["per_cv"] == {"a": 0.5, "b": 0.5, "c": 0.5}
    assert out["held_out"]["mean"] == pytest.approx(0.5)   # below the in-sample 0.667: overfitting shows
    s = out["fold_summary"]
    assert (s["distinct"], s["most_common"], s["most_common_count"]) == (2, "0/0/1", 2)


def test_leave_one_out_needs_two_cvs():
    with pytest.raises(ValueError):
        W.leave_one_out(GRID, flat(), ["a"])


def test_report_table_and_figure(tmp_path):
    from scripts.tune_weights import grid_figure, weights_table
    table = flat()
    table[idx(0.6, 0.3, 0.1)] = {"a": 0.8, "b": 0.7, "c": 0.6}
    out = W.tune(GRID, table, ["a", "b", "c"])
    tex = weights_table(out, "Late fusion (coverage) + rules, Multilingual MiniLM-L12")
    assert r"\label{tab:weights}" in tex and "0.700" in tex and "rank 2 of 66" in tex
    assert tex.count(r"\\") >= 4
    pytest.importorskip("matplotlib")
    path = tmp_path / "fig.pdf"
    assert grid_figure(out, path) and path.stat().st_size > 1000
