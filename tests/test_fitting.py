from app.analysis.fitting import fit_poly, clamp_degree

ALL = ["early", "noon", "afternoon", "evening"]


def test_degree_has_effect():
    xs = [0, 1, 2, 3, 4]
    ys = [0, 1, 4, 9, 16]
    f1 = fit_poly(xs, ys, 1)
    f2 = fit_poly(xs, ys, 2)
    assert len(f1) == 5 and len(f2) == 5
    assert any(abs(a - b) > 1e-3 for a, b in zip(f1, f2))


def test_clamp_out_of_range():
    assert clamp_degree(0) == 0
    assert clamp_degree(-5) == 0
    assert clamp_degree(99) == 6


def test_does_not_modify_input():
    xs = [0, 1, 2]
    ys = [0, 10, 0]
    ox = list(xs)
    oy = list(ys)
    fit_poly(xs, ys, 2)
    assert xs == ox and ys == oy


def test_too_few_points():
    assert fit_poly([1], [2], 2) == []


def test_degree_zero_is_constant():
    out = fit_poly([0, 1, 2], [3, 6, 9], 0)
    assert len(out) == 3
    assert all(abs(v - 6.0) < 1e-9 for v in out)


def test_eval_at_other_points():
    xs = [0, 1, 2]
    ys = [0, 1, 4]  # exact quadratic
    out = fit_poly(xs, ys, 2, eval_xs=[0.5, 1.5, 3])
    assert len(out) == 3
    assert abs(out[0] - 0.25) < 1e-9
    assert abs(out[1] - 2.25) < 1e-9
    assert abs(out[2] - 9.0) < 1e-9
    assert xs == [0, 1, 2] and ys == [0, 1, 4]
