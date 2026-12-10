# Paper scaffold

`main.tex` is a structure with method text drawn from the docs. It also `\input`s tables
that `tb report build` generates under `results/`. Rules:

- Every number comes from `results/` (regenerate with
  `uv run python -m triagebench report build --all`); never type one by hand.
- `references.bib` holds only entries whose source was read
  (`docs/notes/paper_sources.md`). Unchecked candidates stay commented out under
  TODO-VERIFY.
- `\todo{}` marks text the authors still have to write; `\todoverify{}` marks a claim or
  reference without a checked source. Search for both before submission.

Build (no LaTeX distribution is installed on the reference machine; any TeX Live with
`latexmk` works):

```bash
cd paper && latexmk -pdf main.tex
```
