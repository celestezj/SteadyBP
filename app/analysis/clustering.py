"""1D optimal segmentation with penalty-based K selection.

Readings of one day are sorted by time and split into contiguous segments so
that within-segment time dispersion is minimised. The number of segments K is
chosen by adding a fixed penalty per extra segment (BIC-like). A fixed time
threshold is deliberately NOT used.
"""

INF = float("inf")


def _var_cost(values):
    n = len(values)
    if n <= 1:
        return 0.0
    s = 0.0
    s2 = 0.0
    for v in values:
        s += v
        s2 += v * v
    return s2 - s * s / n


def _segment_costs(times):
    n = len(times)
    ps = [0.0] * (n + 1)
    ps2 = [0.0] * (n + 1)
    for i in range(n):
        ps[i + 1] = ps[i] + times[i]
        ps2[i + 1] = ps2[i] + times[i] * times[i]

    def cost(i, j):
        # inclusive i..j
        cnt = j - i + 1
        s = ps[j + 1] - ps[i]
        s2 = ps2[j + 1] - ps2[i]
        return s2 - s * s / cnt

    return cost


def best_segmentation(times, k):
    """Optimal contiguous segmentation of ``times`` into exactly ``k`` parts.

    Returns ``(segments, cost)`` where segments are inclusive ``(i, j)`` index
    pairs over ``times``.
    """
    n = len(times)
    if n == 0:
        return [], 0.0
    if k > n:
        k = n
    cost = _segment_costs(times)
    dp = [[INF] * (n + 1) for _ in range(k + 1)]
    back = [[-1] * (n + 1) for _ in range(k + 1)]
    dp[0][0] = 0.0
    for kk in range(1, k + 1):
        for j in range(1, n + 1):
            best = INF
            best_i = -1
            for i in range(kk - 1, j):
                cand = dp[kk - 1][i] + cost(i, j - 1)
                if cand < best:
                    best = cand
                    best_i = i
            dp[kk][j] = best
            back[kk][j] = best_i
    segments = []
    j = n
    kk = k
    while kk > 0:
        i = back[kk][j]
        segments.append((i, j - 1))
        j = i
        kk -= 1
    segments.reverse()
    return segments, dp[k][n]


def cluster_times(times, penalty, max_k=4):
    """Cluster sorted ``times`` into 1..max_k groups.

    Returns ``(clusters, merged)`` where ``clusters`` is a list of index lists
    (ascending time order) and ``merged`` is True when a natural split of more
    than ``max_k`` groups was folded down to ``max_k``.
    """
    n = len(times)
    if n == 0:
        return [], False
    upper = min(n, 8)
    best = None
    for k in range(1, upper + 1):
        segments, cost = best_segmentation(times, k)
        objective = cost + penalty * (k - 1)
        if best is None or objective < best[0] - 1e-9:
            best = (objective, k, segments)
    _, _, segments = best
    clusters = [list(range(i, j + 1)) for (i, j) in segments]
    merged = False
    while len(clusters) > max_k:
        best_idx = 0
        best_inc = None
        for idx in range(len(clusters) - 1):
            left = clusters[idx]
            right = clusters[idx + 1]
            before = _var_cost([times[k] for k in left]) + _var_cost([times[k] for k in right])
            after = _var_cost([times[k] for k in left + right])
            inc = after - before
            if best_inc is None or inc < best_inc:
                best_inc = inc
                best_idx = idx
        clusters[best_idx] = clusters[best_idx] + clusters[best_idx + 1]
        del clusters[best_idx + 1]
        merged = True
    return clusters, merged
