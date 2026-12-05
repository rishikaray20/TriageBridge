# Statistics implementation: verified APIs and facts

Verified 2026-12-05 for work package M (`src/triagebench/evaluation/`), against the
installed packages in `.venv/Lib/site-packages` (numpy 2.5.5, hypothesis 6.155.7) on the
reference Windows machine. scipy is not usable natively (ADR 0016), so nothing here uses it.

## numpy 2.5.5

| API | Verified | Source |
|---|---|---|
| `numpy.random.default_rng(seed)` | accepts an int, a sequence of non-negative ints, `SeedSequence`, ... ; returns `Generator` | `numpy/random/_generator.pyi` line 769; called with `[seed, k1, k2]` in a REPL |
| `Generator.multinomial(n, pvals, size=None)` | `n` may be "int or array-like of ints" and broadcasts; the last `pvals` entry is taken as the remainder as long as `sum(pvals[:-1]) <= 1`; output shape = broadcast of `n` + `(len(pvals),)` | docstring (`Generator.multinomial.__doc__`), REPL: `multinomial([0, 5, 10], [0.2, 0.8])` -> shape (3, 2), row sums 0, 5, 10 |
| `Generator.integers(low, high, size)` | high exclusive by default (`endpoint=False`), int64 | `_generator.pyi` line 467 ff.; REPL dtype `int64` |
| `Generator.permutation(x)` | int `x` -> permuted `arange(x)` | docstring |
| `numpy.quantile(a, q, ..., method="linear")` | default method `"linear"` (Hyndman-Fan type 7) | `numpy/lib/_function_base_impl.py` line 4269 |
| `numpy.divide(a, b, out=..., where=...)` | only writes where `where` is true; used to keep NaN for empty denominators without the RuntimeWarning that `filterwarnings = error` would turn into a test failure | numpy ufunc docs; unit test `test_rates_from_counts_by_hand` |

The multinomial shortcut for the alert-level bootstrap is exact, not an approximation:
drawing n alerts i.i.d. uniformly from the sample and counting the categories gives
Multinomial(n, observed category shares) (definition of the multinomial distribution).
Summing k independent Multinomial(n_s, p) vectors gives Multinomial(k n_s, p), which the
clustered bootstrap uses.

## Python standard library

- `math.comb(n, k)` returns the exact integer binomial coefficient (Python >= 3.8 docs).
- `int / int` true division of arbitrarily large ints is correctly rounded (it does not
  convert both operands to float first); `2 / 2**3000` gives `0.0`, and
  `(2 * tail) / 2**3000` near 1 is exact enough to cap at 1 (checked in a REPL and in
  `test_mcnemar_handles_large_counts_exactly`).

## hypothesis 6.155.7

Pinned in `pyproject.toml` (`docs/notes/dependencies.md`, Smart App Control). It was in
`uv.lock` but not yet installed in the native `.venv`; installed from the lock's version with
`uv pip install hypothesis==6.155.7 sortedcontainers==2.4.0` (the lock's only dependency of
hypothesis), pure-Python wheels.

Signatures checked with `inspect.signature` on the installed package:

- `settings(parent=None, *, max_examples, derandomize, database, verbosity, phases,
  stateful_step_count, report_multiple_bugs, suppress_health_check, deadline, print_blob,
  backend)`; tests use `deadline=None` and `database=None` (no `.hypothesis/` directory
  is written, so unit tests do no I/O beyond `tmp_path`).
- `strategies.lists(elements, *, min_size=0, max_size=None, unique_by=None, unique=False)`,
  `integers(min_value, max_value)`, `floats(min_value, max_value, *, allow_nan, ...)`,
  `tuples(*args)`, `booleans()`; `.filter(pred)`.

## Statistical definitions (sources)

- McNemar's exact test: the conditional binomial test on discordant pairs, two-sided
  p = min(1, 2 P(X <= min(b, c))), X ~ Bin(b + c, 1/2). Fagerland, Lydersen and Laake (2013),
  "The McNemar test for binary matched-pairs data: mid-p and asymptotic are better than
  exact conditional", BMC Medical Research Methodology 13:91 (we use the exact conditional
  version as pre-registered).
- Holm (1979), "A simple sequentially rejective multiple test procedure", Scandinavian
  Journal of Statistics 6(2): 65-70. Adjusted p-values as in R's `p.adjust(method="holm")`:
  cummax of (m - i + 1) p_(i), capped at 1.
- Percentile bootstrap: Efron and Tibshirani (1993), An Introduction to the Bootstrap,
  ch. 13. Cluster (two-stage) bootstrap: Davison and Hinkley (1997), Bootstrap Methods and
  their Application, section 3.8.
- Sample quantile type 7: Hyndman and Fan (1996), "Sample quantiles in statistical
  packages", The American Statistician 50(4).
