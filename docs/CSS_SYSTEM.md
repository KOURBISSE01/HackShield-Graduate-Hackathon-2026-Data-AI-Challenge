# Système visuel VeriClaim

La page Streamlit utilise un thème clair de revue d'assurance : en-tête bleu profond, fond gris bleuté, cartes blanches, accent pétrole et couleurs sémantiques pour les décisions. La mise en page est responsive, reste construite avec les composants Streamlit natifs et ne requiert aucune dépendance UI supplémentaire.

## Identité visuelle

`.streamlit/config.toml` définit l'accent (`#176b87`), le fond (`#f4f7fb`), les surfaces (`#ffffff`) et le texte (`#14283f`). `app.py` injecte des variables CSS et le style de composants après `st.set_page_config()`.

Le bandeau de marque met en avant **VeriClaim**, le contexte Alpha Tech, une promesse courte et la mention « Synthetic demo ». Le flux principal est segmenté en cartes numérotées :

1. **Review setup** — origine du dossier et mode extraction.
2. **Claim file** — dossier synthétique ou téléversé et pièces.
3. **Decision** — décision, résumé métrique et justification.
4. **Reassessment** — ajout/remplacement de pièce et historique.

## Hiérarchie de la décision

Les quatre métriques restent visibles sans ouvrir les détails : couverture, route, score de signal fraude et montant éligible. Une bannière à bord coloré indique couvert (vert), revue (ambre) ou non couvert (rouge). La justification suit immédiatement. Les signaux, blocages, demandes de preuve, pièces, clauses, piste d'audit, provenance et téléchargements restent accessibles dans des panneaux repliables afin de ne pas surcharger la première lecture.

Les libellés de métriques (`Coverage`, `Route`, `Fraud signal score`, `Eligible amount (EUR)`) sont des contrats utilisés par les tests UI ; les modifier implique de mettre à jour les assertions correspondantes.

## Responsive et accessibilité

- Largeur maximale 1240 px et marges réduites sous 700 px.
- Bandeau adaptable, badge de démo masqué aux petits écrans.
- Les choix d'entrée/mode sont horizontaux quand l'espace le permet.
- Les états ne sont pas signalés par la couleur seule : chaque bannière garde son libellé.
- Aucun JS ni composant externe ; uniquement du CSS statique et Streamlit natif.

Les couleurs ont été choisies pour une hiérarchie lisible mais les contrastes de l'ensemble du thème ne sont **pas certifiés WCAG** par un audit automatisé. Vérifier les variantes de navigateur/thème avant une utilisation de production.

## Vérification visuelle

La page a été ouverte dans Chromium à 1365×768. Le bandeau de marque, les contrôles de configuration et la carte dossier sont visibles avant le lancement ; après une soumission locale, la bannière verte, les quatre métriques, la justification et les panneaux de détails sont rendus. Les valeurs calculées du navigateur confirment le gradient bleu profond du bandeau, les coins arrondis et le fond vert de la bannière de succès.

## Fichiers

- `.streamlit/config.toml` — thème global.
- `app.py` — CSS, bandeau de marque, cartes de sections et hiérarchie de résultat.
