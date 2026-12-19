r"""Susceptibility under a grid: 3-D inversion with smoothness, depth weighting and bounds.

The question
------------
Which distribution of susceptibility in the ground could cause the anomaly on this grid?
The ground is divided into rectangular cells and the susceptibility of every cell is
found (Li & Oldenburg, 1996). There are far more cells than readings, so infinitely many
distributions fit the data equally well. The inversion picks the one that is simplest in
a stated sense:

.. math::

    \min_{0 \le m \le m_{max}}\; \sum_i \Big(\frac{d_i - (Gm)_i - t_i}{\sigma}\Big)^2
    + \beta\,\Big[\alpha_s \|w m\|^2 + L_x^2\|\partial_x (w m)\|^2 + L_y^2\|\partial_y (w m)\|^2
    + L_z^2\|\partial_z (w m)\|^2\Big]

* **Smoothness** (the last three terms): neighbouring cells should be alike. Sharp
  boundaries therefore come out blurred.
* **Depth weighting** w(z) = (z + z₀)^(-3/2): without it every source would be put in the
  top layer, because shallow cells explain any anomaly with the least susceptibility. The
  weight cancels the natural decay of a cell's effect with depth; z₀ is found from the
  kernel itself.
* **Bounds**: susceptibility is not negative (and not above a chosen maximum).
* **β** balances fit against simplicity. It is chosen so that the misfit equals what the
  stated data error σ predicts (the *discrepancy principle*): fitting better than that
  would turn noise into geology.

Method
------
Cells lie exactly under the grid nodes, at a constant height below the sensor, so the
field of a layer is a convolution of its susceptibility with the field of one cell. That
is exact (no approximation) and is done with the FFT, so G is never stored. The kernels
are the prism formulas of :mod:`magsurvey.modelling.prism`. The bounded quadratic problem
is solved by projected conjugate gradients (Moré & Toraldo, 1991).

The zero level
--------------
t_i is the background: what the sources under the grid do not cause. It matters more than
any other choice. A wide, thin, deep slab has an almost constant field, so if a constant is
fitted *together with* the model, the two trade places: in our tests with one block of known
size (top at 30, 80 and 150 m) that put the centre of the model 80 to 160 m too deep. The
background should therefore be removed first (``edge_level`` gives a simple estimate);
``trend="constant"`` and ``"plane"`` are there to show how much the answer depends on it.

What can be trusted
-------------------
In the same tests, with the level taken from the edges, the strongest cell was at most one
cell away on the map, but 10 to 65 m below the block's centre (centres at 80 to 200 m). The
*amount* of magnetisation was not well determined: 1.1 to 2.7 times the true susceptibility
x volume, worst for inclined fields, because weak magnetisation spread over a wide layer has
almost no field. Nor was the susceptibility: for blocks of 0.05 SI the largest value was 0.065
at 80 m and 0.007 at 200 m, because a deep body is smeared over a larger volume. Read the
position and outline of the strong parts; do not read tonnages or rock susceptibilities, and
do not read the weak, deep parts as geology.

Assumptions: flat ground (the sensor at one height above the top of the model), induced
magnetisation (or one common direction that you give), no self-demagnetisation.

Validation (``tests/test_inversion3d.py``): G equals the summed prisms; its transpose passes
the dot-product test; a small problem gives the same model as SciPy's dense bounded
least-squares solver; blocks with a known susceptibility are found at the right place.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from magsurvey.core.directions import direction_vector
from magsurvey.core.errors import ParameterError
from magsurvey.core.units import CM, MU_0
from magsurvey.modelling.bodies import InducingField
from magsurvey.modelling.prism import Prism, prism_tensor

MAX_CELLS = 2_000_000

#: Above this neighbour correlation, a misfit still holds part of the anomaly. Measured on synthetic line
#: surveys, gridded: 0.59-0.66 with the right data error, 0.77-0.87 with twice and 0.86-0.95 with four times
#: the right one (docs/VALIDATION.md). Errors that are independent from cell to cell give about 0.
MISFIT_PATTERN = 0.75


def layer_edges(top: float, first: float, depth: float, n_max: int = 60, growth: float | None = None) -> np.ndarray:
    """Depths of the layer boundaries: ``first`` thick at the top, growing downwards to ``depth``.

    Resolution falls with depth, so equally thin layers at depth would add cells but no
    information. The growth per layer is 1.1 unless given.
    """
    if not (first > 0 and depth > first):
        raise ParameterError("The model's depth must be larger than the thickness of its first layer.")
    g = 1.1 if growth is None else float(growth)
    t, total = [], 0.0
    while total < depth * (1 - 1e-9):
        t.append(first * g ** len(t))
        total += t[-1]
        if len(t) > n_max:
            raise ParameterError(f"More than {n_max} layers are needed; use a thicker first layer or a smaller depth.")
    t = np.array(t) * (depth / total)
    return float(top) + np.r_[0.0, np.cumsum(t)]


@dataclass
class ForwardOperator:
    """TMI (nT) on an (ny, nx) grid from susceptibilities in (nz, ny+2·pad, nx+2·pad) cells.

    ``edges``: depths of the layer boundaries below the datum; ``height``: sensor height
    above the datum. ``magnetization``: direction (inclination, declination) if it is not
    the main field's.
    """

    shape: tuple[int, int]
    dx: float
    dy: float
    edges: np.ndarray
    height: float
    inducing: InducingField
    pad: tuple[int, int] = (0, 0)
    magnetization: tuple[float, float] | None = None
    kernels: np.ndarray = field(init=False, repr=False)

    def __post_init__(self) -> None:
        ny, nx = self.shape
        py, px = self.pad
        self.edges = np.asarray(self.edges, float)
        if self.height + self.edges[0] <= 0:
            raise ParameterError("The sensor must be above the top of the model.")
        self.model_shape = (self.edges.size - 1, ny + 2 * py, nx + 2 * px)
        my, mx = self.model_shape[1:]
        # offsets (data node minus cell centre) that occur: from -(n - 1 + pad) to n - 1 + pad
        ry, rx = ny - 1 + py, nx - 1 + px
        ox, oy = np.meshgrid(self.dx * np.arange(-rx, rx + 1), self.dy * np.arange(-ry, ry + 1))
        f = self.inducing.direction
        m = f if self.magnetization is None else direction_vector(*self.magnetization)
        unit = CM * 1e9 * self.inducing.intensity_nt * 1e-9 / MU_0
        ker = np.empty((self.model_shape[0], *ox.shape))
        for k in range(self.model_shape[0]):
            cell = Prism(-self.dx / 2, self.dx / 2, -self.dy / 2, self.dy / 2, -self.edges[k + 1], -self.edges[k])
            vxx, vyy, vzz, vxy, vxz, vyz = prism_tensor(ox, oy, np.full(ox.shape, self.height), cell)
            ker[k] = unit * (f[0] * (vxx * m[0] + vxy * m[1] + vxz * m[2]) + f[1] * (vxy * m[0] + vyy * m[1] + vyz * m[2])
                             + f[2] * (vxz * m[0] + vyz * m[1] + vzz * m[2]))
        self.kernels = ker
        from scipy.fft import next_fast_len
        self._fft = (next_fast_len(ker.shape[1] + my - 1, real=True), next_fast_len(ker.shape[2] + mx - 1, real=True))
        self._origin = (ry + py, rx + px)  # output index of data node (0, 0)
        self._khat = self._rfft(ker).astype(np.complex64 if ker.size > 4e7 else np.complex128)

    def _rfft(self, a):
        from scipy.fft import rfft2
        return rfft2(a, s=self._fft, axes=(-2, -1), workers=-1)

    def _irfft(self, a):
        from scipy.fft import irfft2
        return irfft2(a, s=self._fft, axes=(-2, -1), workers=-1)

    def forward(self, m: np.ndarray) -> np.ndarray:
        """Field (ny, nx) of the model ``m`` (nz, my, mx)."""
        y0, x0 = self._origin
        full = self._irfft((self._khat * self._rfft(m)).sum(0))
        # data node j sees cell c (with its padding) at kernel index (j + pad - c) + r
        return full[y0:y0 + self.shape[0], x0:x0 + self.shape[1]]

    def adjoint(self, r: np.ndarray) -> np.ndarray:
        """Transpose of :meth:`forward`."""
        y0, x0 = self._origin
        buf = np.zeros(self._fft)
        buf[y0:y0 + self.shape[0], x0:x0 + self.shape[1]] = r
        out = self._irfft(np.conj(self._khat) * self._rfft(buf)[None])
        return out[:, :self.model_shape[1], :self.model_shape[2]]


def edge_level(grid: np.ndarray, rings: int = 1) -> float:
    """Median of the outermost valid nodes of a grid: an estimate of its background level."""
    g = np.asarray(grid, float)
    ok = np.isfinite(g)
    if not ok.any():
        raise ParameterError("The grid holds no data.")
    inner = ok.copy()
    for _ in range(rings):
        p = np.pad(inner, 1, constant_values=False)
        inner = inner & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    edge = ok & ~inner
    return float(np.median(g[edge]))


def neighbour_correlation(grid: np.ndarray) -> float:
    """How much neighbouring nodes agree: 0 for independent errors, near 1 for a smooth pattern."""
    r = np.asarray(grid, float)
    r = r - np.nanmean(r)
    pairs = np.concatenate([(r[:, :-1] * r[:, 1:]).ravel(), (r[:-1] * r[1:]).ravel()])
    pairs = pairs[np.isfinite(pairs)]
    power = float(np.nanmean(r**2))
    return float(pairs.mean() / power) if pairs.size and power > 0 else 0.0


def depth_weights(op: ForwardOperator, exponent: float = 3.0) -> tuple[np.ndarray, float]:
    """(w per layer, z₀): w = (z + z₀)^(-exponent/2), scaled to 1 at the top.

    z₀ is chosen so that (z + z₀)^-3 follows the kernel's decay directly under the
    sensor, as proposed by Li & Oldenburg (1996); z is the depth of the layer's middle.
    """
    from scipy.optimize import minimize_scalar

    z = 0.5 * (op.edges[1:] + op.edges[:-1]) - op.edges[0]
    thick = np.diff(op.edges)
    ny, nx = op.shape
    # strongest effect per unit thickness near the sensor: independent of the field's inclination
    c = np.abs(op.kernels).reshape(len(z), -1).max(1) / thick
    top = op.height + op.edges[0]

    def misfit(logz0):
        t = -3.0 * np.log(z + np.exp(logz0))
        r = np.log(c) - t
        return float(np.sum((r - r.mean()) ** 2))

    if z.size < 2:
        return np.ones_like(z), float(top)
    best = minimize_scalar(misfit, bounds=(np.log(1e-3 * top + 1e-12), np.log(top + z[-1])), method="bounded")
    z0 = float(np.exp(best.x))
    w = (z + z0) ** (-exponent / 2)
    return w / w[0], z0


@dataclass(frozen=True)
class InversionResult:
    #: Susceptibility (SI), (nz, ny, nx), without the padding cells.
    model: np.ndarray
    predicted: np.ndarray
    trend: np.ndarray
    #: Misfit: sum of (residual / noise)^2, and the number of data.
    chi2: float
    n_data: int
    beta: float
    reached_target: bool
    history: tuple[dict, ...]
    z0: float
    noise: float
    #: Largest susceptibility in the padding cells, to show whether sources outside the grid matter.
    padding_max: float


def _solve_bounded(hess, g0, m, lo, hi, *, precond, tol: float, max_iter: int, cancel=None) -> tuple[np.ndarray, int]:
    """Minimise ½ mᵀHm − g0ᵀm for lo ≤ m ≤ hi by projected conjugate gradients.

    Each round finds the cells held on a bound (active set) and runs conjugate gradients
    on the rest, with a projected line search (Moré & Toraldo, 1991). ``hess(m)`` applies H.
    """
    m = np.clip(m, lo, hi)
    hm = hess(m)
    n_it = 0
    start = None
    while n_it < max_iter:
        grad = hm - g0
        at_lo, at_hi = m <= lo, m >= hi
        free = ~((at_lo & (grad >= 0)) | (at_hi & (grad <= 0)))
        pg = np.where(free, grad, 0.0)
        norm = float(np.sqrt((pg * pg * precond).sum()))
        start = norm if start is None else max(start, norm)
        if norm <= tol * start or norm == 0.0:
            break
        # conjugate gradients on the free cells
        free &= ~((at_lo & (grad > 0)) | (at_hi & (grad < 0)))
        r = -np.where(free, grad, 0.0)
        z = precond * r
        p, rz = z.copy(), float((r * z).sum())
        step, hstep = np.zeros_like(m), np.zeros_like(m)
        rz0 = rz
        for _ in range(25):
            hp = hess(p)
            n_it += 1
            curv = float((p * hp).sum())
            if curv <= 0:
                break
            a = rz / curv
            step += a * p
            hstep += a * hp
            r = np.where(free, r - a * hp, 0.0)
            z = precond * r
            new = float((r * z).sum())
            if new <= 0.01 * rz0 or n_it >= max_iter:
                break
            p = z + (new / rz) * p
            rz = new
            if cancel is not None:
                cancel()
        # projected line search on the quadratic
        trial = m + step
        if (trial >= lo).all() and (trial <= hi).all():
            m, hm = trial, hm + hstep
            continue
        f0 = 0.5 * float((m * hm).sum()) - float((g0 * m).sum())
        t = 1.0
        while True:
            trial = np.clip(m + t * step, lo, hi)
            ht = hess(trial)
            n_it += 1
            f1 = 0.5 * float((trial * ht).sum()) - float((g0 * trial).sum())
            if f1 <= f0 + 1e-4 * float((grad * (trial - m)).sum()) or t < 1e-6:
                break
            t *= 0.5
        m, hm = trial, ht
    return m, n_it


def invert(data: np.ndarray, op: ForwardOperator, *, noise: float, trend: str = "none",
           upper: float = 1.0, lower: float = 0.0, smoothness: tuple[float, float, float] | None = None, alpha_s: float = 1.0,
           depth_exponent: float = 3.0, target: float = 1.0, max_rounds: int = 14, tol: float = 1e-3,
           max_iter: int = 300, progress=None, cancel=None, beta: float | None = None) -> InversionResult:
    """Invert an anomaly grid (NaN = no data).

    ``smoothness``: the length scales (Lx, Ly, Lz) of the objective, in length units
    (default: two cells each way, and two mean layer thicknesses). ``trend``: "none",
    "constant" or "plane" (see the module notes before using the last two). ``target``:
    wanted misfit per datum. ``beta``: use this trade-off instead of searching for the target.
    """
    d = np.asarray(data, float)
    if d.shape != op.shape:
        raise ParameterError(f"The data grid is {d.shape}, the operator expects {op.shape}.")
    ok = np.isfinite(d)
    n = int(ok.sum())
    if n < 20:
        raise ParameterError("Fewer than 20 grid nodes have data.")
    if not noise > 0:
        raise ParameterError("The data error must be above 0 nT.")
    if not upper > lower:
        raise ParameterError("The susceptibility limits must satisfy lower < upper.")
    nz, my, mx = op.model_shape
    w1, z0 = depth_weights(op, depth_exponent)
    w = w1[:, None, None]
    thick = np.diff(op.edges)
    mid = 0.5 * (op.edges[1:] + op.edges[:-1])
    lx, ly, lz = smoothness if smoothness is not None else (2 * op.dx, 2 * op.dy, 2 * float(thick.mean()))
    vol = (thick / thick.mean())[:, None, None]  # cells of a thicker layer count for more

    # -- trend: projected out of data and model response (fitted exactly for every model) ---
    yy, xx = np.mgrid[0:op.shape[0], 0:op.shape[1]]
    cols = {"none": [], "constant": [np.ones(op.shape)],
            "plane": [np.ones(op.shape), xx - xx.mean(), yy - yy.mean()]}
    if trend not in cols:
        raise ParameterError(f"Unknown trend {trend!r}; choose none, constant or plane.")
    basis = np.array([c[ok] for c in cols[trend]]).T.reshape(n, -1)
    q = np.linalg.qr(basis)[0] if basis.shape[1] else np.zeros((n, 0))

    def project(v):
        return v - q @ (q.T @ v)

    obs = project(d[ok]) / noise

    def gw(u):  # weighted model u = w m -> normalised data
        return project(op.forward(u / w)[ok]) / noise

    def gwt(r):
        buf = np.zeros(op.shape)
        buf[ok] = project(r) / noise
        return op.adjoint(buf) / w

    hz = np.diff(mid)[:, None, None] if nz > 1 else None

    def reg(u):
        out = alpha_s * vol * u
        for axis, length, h in ((2, lx, op.dx), (1, ly, op.dy)):
            if u.shape[axis] < 2 or length == 0:
                continue
            g = np.diff(u, axis=axis) * vol * (length / h) ** 2
            a, b = [slice(None)] * 3, [slice(None)] * 3
            a[axis], b[axis] = slice(None, -1), slice(1, None)
            out[tuple(a)] -= g
            out[tuple(b)] += g
        if nz > 1 and lz:
            g = np.diff(u, axis=0) * (lz / hz) ** 2
            out[:-1] -= g
            out[1:] += g
        return out

    reg_diag = alpha_s * vol * np.ones(op.model_shape)
    for axis, length, h in ((2, lx, op.dx), (1, ly, op.dy)):
        if op.model_shape[axis] > 1 and length:
            c = np.full(op.model_shape[axis], 2.0)
            c[[0, -1]] = 1.0
            shp = [1, 1, 1]
            shp[axis] = -1
            reg_diag = reg_diag + vol * (length / h) ** 2 * c.reshape(shp)
    if nz > 1 and lz:
        c = np.zeros((nz, 1, 1))
        c[:-1] += (lz / hz) ** 2
        c[1:] += (lz / hz) ** 2
        reg_diag = reg_diag + c
    k2 = (op.kernels**2).sum((1, 2))[:, None, None] / (w**2 * noise**2)  # diagonal of GᵀG, ignoring the edges

    rhs = gwt(obs)
    lo, hi = lower * w, upper * w
    u = np.clip(np.zeros(op.model_shape), lo, hi)
    history: list[dict] = []

    def solve(b, u):
        u, it = _solve_bounded(lambda v: gwt(gw(v)) + b * reg(v), rhs, u, lo, hi,
                               precond=1.0 / (k2 + b * reg_diag), tol=tol, max_iter=max_iter, cancel=cancel)
        chi2 = float(((obs - gw(u)) ** 2).sum())
        history.append({"beta": b, "chi2_per_datum": chi2 / n, "iterations": it})
        if progress is not None:
            progress(len(history), chi2 / n)
        if cancel is not None:
            cancel()
        return u, chi2

    start_chi2 = float((obs**2).sum())
    if beta is not None:
        u, chi2 = solve(float(beta), u)
        best_beta, reached = float(beta), chi2 <= 1.05 * target * n
    elif start_chi2 <= target * n:
        chi2, best_beta, reached = start_chi2, float("inf"), True  # nothing above the noise: no susceptibility is needed
    else:
        # largest beta: data and model terms balance on the steepest-descent direction
        p = np.clip(rhs, 0, None) if lower >= 0 else rhs
        b = float((gw(p) ** 2).sum() / max(float((p * reg(p)).sum()), 1e-300))
        want = target * n
        high = low = None  # (log beta, log chi2) on either side of the target
        points = []
        reached = False
        for _ in range(max_rounds):
            u, chi2 = solve(b, u)
            best_beta = b
            if abs(chi2 / want - 1) < 0.05:
                reached = True
                break
            point = (np.log(b), np.log(chi2))
            points.append(point)
            if chi2 > want:
                if low is None and high is not None and chi2 > 0.97 * np.exp(high[1]) and b < 1e-6 * history[0]["beta"]:
                    break  # the misfit no longer falls: the model cannot explain the rest
                high = point
            else:
                low = point
            if high is None:
                b *= 8.0
            elif low is None:
                factor = 0.1
                if len(points) > 1:  # follow the slope of the last two rounds, but not too far at once
                    (b1, c1), (b2, c2) = points[-2:]
                    slope = max((c1 - c2) / max(b1 - b2, 1e-9), 0.2)
                    factor = float(np.clip(np.exp((np.log(want) - c2) / slope), 0.01, 0.5))
                b *= factor
            else:  # between the two, on a straight line in log-log
                f = (np.log(want) - low[1]) / (high[1] - low[1])
                b = float(np.exp(low[0] + min(max(f, 0.1), 0.9) * (high[0] - low[0])))
        reached = reached or chi2 <= want
    m = u / w
    pred = op.forward(m)
    coef, *_ = np.linalg.lstsq(basis, (d - pred)[ok], rcond=None) if basis.shape[1] else (np.zeros(0),)
    tr = sum((c * b for c, b in zip(coef, cols[trend])), np.zeros(op.shape))
    py, px = op.pad
    inner = m[:, py:my - py, px:mx - px]
    outside = m.copy()
    outside[:, py:my - py, px:mx - px] = 0
    return InversionResult(inner, pred + tr, tr, chi2, n, best_beta, bool(reached), tuple(history), z0, float(noise),
                           float(np.abs(outside).max()) if py or px else 0.0)
