# Report figures: palette, matplotlib facts, checks (verified 2026-12-10)

## Palette

Categorical slots in fixed order (`adapters/reporting/matplotlib_figures.py`, `PALETTE`):
`#257de0 #f47230 #00b894 #f2a600 #ee7fac #008a17 #6a4ce2 #ec4647` (blue, orange, aqua,
yellow, magenta, green, violet, red), the reference palette of the dataviz skill.

Validator output (`node scripts/validate_palette.js "<8 hexes>" --mode light`, white surface):

| Check | Result |
|---|---|
| Lightness band | PASS, all 8 inside L 0.43 to 0.78 |
| Chroma floor | PASS, all 8 >= 0.1 |
| CVD separation (adjacent pairs) | PASS, worst #f2a600 / #00b894 Delta E 11.8 (protan); tritan 5.6 |
| Normal-vision floor | PASS, worst #ee7fac / #f2a600 Delta E 20.5 |
| Contrast vs surface | WARN, four slots under 3:1 (orange 2.88, aqua 2.54, yellow 2.05, magenta 2.54) |

The WARN obliges visible labels or a table view: every point is labelled directly, every
series has its own marker shape (`MARKERS`), and every figure has a table with the same
numbers in `report.md` and `tables.tex`. Text, axes and grid use neutral greys, never a
series colour.

## matplotlib 3.11.2 facts used

- `matplotlib.figure.Figure` is used without pyplot; `Figure.savefig` chooses the PDF or
  Agg canvas from the suffix. Rendering PDF and PNG natively on this Windows host works
  (already recorded in `docs/notes/dependencies.md`).
- `Axes.boxplot(..., vert=False)` raises `MatplotlibDeprecationWarning` in 3.11 ("vert: bool
  was deprecated in Matplotlib 3.11 and will be removed in 3.13. Use orientation"); the
  writer passes `orientation="horizontal"` (checked: `orientation` is a parameter of
  `Axes.boxplot` in the installed version).
- Free `figure.text` overlapped the x-axis label under the constrained layout (seen in the
  first E4 render); `Figure.supxlabel` gets its own space, so the figure note uses it.
- `savefig(metadata={"CreationDate": None, "Creator": None, "Producer": None})` for PDF and
  `{"Software": None}` for PNG remove the varying fields; the unit test
  `test_equal_data_gives_equal_files` checks byte equality.

## Visual checks

The E4 trade-off, the E0b forest and latency figures and a synthetic two-model forest were
rendered and inspected. Fixes from that inspection: labels near the right edge go to the
left of their point; the legend sits outside the axes so it cannot cover an interval.
