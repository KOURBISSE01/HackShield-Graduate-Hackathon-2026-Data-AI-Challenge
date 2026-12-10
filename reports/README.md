# Written submission — Alpha Tech

| File | Content |
| --- | --- |
| `RAPPORT_ALPHA_TECH_FINAL.pdf` | Full report, French (13 pages) |
| `RAPPORT_ALPHA_TECH_FINAL_EN.pdf` | Full report, English (15 pages) |
| `report_alpha_tech.tex` | French LaTeX source |
| `report_alpha_tech_en.tex` | English LaTeX source |
| `architecture_diagram.pdf` | Architecture figure (Figure 1) |
| `architecture_diagram.tex` | TikZ source for the figure |

The two PDFs carry the same content; only the language differs. Figures in both come from
`results/evaluation.json` and the test run recorded in `results/tests.xml`.

## Rebuild

From this directory, build the figure once and each report twice (for the table of contents):

```sh
pdflatex -interaction=nonstopmode architecture_diagram.tex
pdflatex -interaction=nonstopmode report_alpha_tech.tex
pdflatex -interaction=nonstopmode report_alpha_tech.tex
cp report_alpha_tech.pdf RAPPORT_ALPHA_TECH_FINAL.pdf

pdflatex -interaction=nonstopmode report_alpha_tech_en.tex
pdflatex -interaction=nonstopmode report_alpha_tech_en.tex
cp report_alpha_tech_en.pdf RAPPORT_ALPHA_TECH_FINAL_EN.pdf
```

Build artifacts (`*.aux`, `*.log`, `*.out`, `*.toc`) are git-ignored; do not commit them.

## Accuracy caveat carried by both reports

Every accuracy figure rests on four public development cases. 4/4 correct is reported with its
95% Clopper–Pearson interval (39.8–100%) so the numbers are not read as production accuracy.
No fraud precision/recall/F1 is claimed: the reference labels are not adjudicated fraud labels.

## Team

- Imane Wakrim — imane.wakrim1-etu@etu.univh2c.ma
- Aymane Kourbisse — aymane.kourbisse-etu@etu.univh2c.ma

Repository: https://github.com/KOURBISSE01/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge
Branch: `BRANCH_Alpha-Tech`
