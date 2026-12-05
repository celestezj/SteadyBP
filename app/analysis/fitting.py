"""Polynomial least-squares curve fitting.

Replaces the ``fit_poly`` helper from the original ``xueya.py`` (not present in
this repo) with an equivalent numpy polyfit. Each polyline is fit
independently; the degree is clamped to a safe 0..6 (and below the point count).
"""

import numpy as np

MIN_DEGREE = 0
MAX_DEGREE = 6


def clamp_degree(degree):
    try:
        degree = int(degree)
    except (TypeError, ValueError):
        degree = 2
    if degree < MIN_DEGREE:
        degree = MIN_DEGREE
    if degree > MAX_DEGREE:
        degree = MAX_DEGREE
    return degree


def fit_poly(xs, ys, degree=2, eval_xs=None):
    """Fit a polynomial to (xs, ys) and return fitted y values at ``eval_xs``.

    ``eval_xs`` defaults to ``xs``. Returns an empty list when there are fewer
    than two points to fit.
    """
    if len(xs) != len(ys):
        raise ValueError("xs and ys must have equal length")
    if len(xs) < 2:
        return []
    deg = clamp_degree(degree)
    deg = min(deg, len(xs) - 1)
    coef = np.polyfit(np.asarray(xs, dtype=float), np.asarray(ys, dtype=float), deg)
    targets = xs if eval_xs is None else eval_xs
    fitted = np.polyval(coef, np.asarray(targets, dtype=float))
    return [float(v) for v in fitted]
