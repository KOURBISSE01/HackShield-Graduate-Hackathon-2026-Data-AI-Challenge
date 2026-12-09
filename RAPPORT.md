# Rapport de remise — Alpha Tech

Fichiers de la remise écrite :

| Fichier | Contenu |
| --- | --- |
| `RAPPORT_ALPHA_TECH_FINAL.pdf` | Rapport PDF complet, 13 pages |
| `report_alpha_tech.tex` | Source LaTeX du rapport |
| `architecture_diagram.pdf` | Diagramme d'architecture (figure 1) |
| `architecture_diagram.tex` | Source TikZ du diagramme |

## Régénérer

```sh
pdflatex -interaction=nonstopmode architecture_diagram.tex
pdflatex -interaction=nonstopmode report_alpha_tech.tex
pdflatex -interaction=nonstopmode report_alpha_tech.tex
cp report_alpha_tech.pdf RAPPORT_ALPHA_TECH_FINAL.pdf
```

Deux passes sont nécessaires pour la table des matières.

## Équipe

- Imane Wakrim — imane.wakrim1-etu@etu.univh2c.ma
- Aymane Kourbisse — aymane.kourbisse-etu@etu.univh2c.ma

Dépôt : https://github.com/KOURBISSE01/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge
Branche : `BRANCH_Alpha-Tech`
