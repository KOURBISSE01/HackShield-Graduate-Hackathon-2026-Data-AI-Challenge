# Checklist de rendu

## Etat Alpha Tech et consignes prioritaires

Les emails organisateurs remplacent les anciennes instructions de publication centrale : utiliser le fork de l'equipe et `BRANCH_<NomEnregistre>`, espaces remplaces par tirets. Si le nom exact est Alpha Tech : `BRANCH_Alpha-Tech` (pas `BRANCH_SQUAD_Alpha-Tech`). Aucun acces en ecriture au depot central n'est requis. Les commandes de verification et generation sont dans README.md.

- Sources locales : `src/`, `app.py`, tests et scripts.
- Mesures generees : `results/evaluation.json` (routage, extraction annotee, resolution documentaire, erreurs automatiques), sorties par dossier et rapport pytest `results/tests.xml`. Les quatre cas publics et le devis unique reutilise ne constituent pas un jeu independant.
- Verification fournisseur separee : `results/live-smoke.json`, succes ou echec observable. Une configuration incomplete bloque l'inference avant appel ; un catalogue accessible ne prouve pas une generation reussie. Renseigner les tarifs confirmes et verifier les plafonds du compte avant validation payante.
- Rapports de remise : `reports/RAPPORT_ALPHA_TECH_FINAL.pdf` (FR) et `reports/RAPPORT_ALPHA_TECH_FINAL_EN.pdf` (EN), sources LaTeX dans `reports/`. `python -m scripts.report` produit un PDF de synthese local non versionne ; il complete les metriques depuis les artefacts, sans inventer de resultat manquant.
- Table membres/emails : présente dans les rapports et `reports/README.md` ; l'équipe doit confirmer son exactitude et l'autorisation de publication avant remise.
- Evaluation independante, repetition de la demo, revue humaine des regles et push : non attestes par ces scripts.
- L'email indique le 11 decembre a minuit. Confirmer le fuseau et le canal du PDF avec `axahackshield.hackthon@axa.com`.

La checklist originale ci-dessous reste celle de remise ; une implementation locale ne prouve ni publication GitHub ni acceptation par les organisateurs.


## A remettre

- [ ] depot lisible avec instructions d'installation ;
- [ ] prototype executable sur au moins un dossier complet ;
- [ ] schema ou contrat de l'EvidenceStore ;
- [ ] au moins une decision avec citations verifiables ;
- [ ] score de fraude et explication des signaux ;
- [ ] cas d'erreur ou de revue humaine ;
- [ ] evaluation avec protocole et chiffres ;
- [ ] limites, cout, latence et risques ;
- [ ] presentation de 5 a 8 minutes ;
- [ ] aucune donnée client ni secret ; seules les coordonnées d'équipe autorisées peuvent figurer dans les rapports.

## Format de demonstration

1. Presenter le dossier entrant.
2. Montrer les sorties des specialistes.
3. Montrer l'EvidenceStore et les identifiants de preuves.
4. Afficher la decision, les citations et le score de fraude.
5. Executer un cas degrade et expliquer le comportement attendu.

## Questions de soutenance

- Quelle partie est deterministe et quelle partie est probabiliste ?
- Comment empechez-vous l'arbitre d'utiliser une piece brute ?
- Comment detectez-vous une citation inventee ?
- Quels cas doivent obligatoirement etre transmis a un humain ?
- Qu'avez-vous mesure, et quelles erreurs restent non mesurees ?