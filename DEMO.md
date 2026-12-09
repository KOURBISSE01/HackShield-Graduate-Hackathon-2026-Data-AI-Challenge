# Démonstration — Alpha Tech (5 à 8 minutes)

Parcours vérifié en local le 9 décembre 2026 : application lancée sur `http://127.0.0.1:8602`,
cas 001, 002 et 003 exécutés dans un navigateur réel. Aucun appel API, mode `local`.

## Avant la démonstration

```sh
cd hackshield-alpha-audit
. .venv/bin/activate
streamlit run app.py --server.address 127.0.0.1
```

Ouvrir `http://127.0.0.1:8501`. Garder un terminal ouvert sur le dépôt pour montrer le code si un évaluateur le demande.

Deux choses à préparer hors écran :

1. Le PDF `reports/RAPPORT_ALPHA_TECH_FINAL.pdf` déjà ouvert (page 5 = figure d'architecture).
2. Le JSON `results/CLM-SYN-003.json` déjà ouvert dans un éditeur pour montrer la trace complète.

Ne pas lancer le mode `live` pendant la démo. Le fournisseur configuré répond `403 client_not_allowed` aux clients SDK (vérifié le 9 décembre 2026) : l'interface l'indique et refuse de basculer, sans repli silencieux. C'est le comportement attendu, pas une panne à corriger devant le jury. Si on pose la question, répondre que le mode live est implémenté et testé hors ligne, et que le fournisseur impose une politique de client incompatible avec une application serveur.

## Déroulé minuté

| Temps | Écran | Ce qu'on dit |
| --- | --- | --- |
| 0:00–0:30 | Page d'accueil | Prototype de tri de sinistres : formulaire + devis + police, décision traçable. Bandeau visible : données synthétiques, extraction locale déterministe, pas de vision. |
| 0:30–1:00 | Formulaire « Claim form and policy inputs » déplié, tableau des pièces | Trois pièces retenues avec leur SHA-256. Les originaux restent en mémoire ; c'est ce qui permet la réévaluation. |
| 1:00–2:00 | Cas 001, **Run assessment** | Résultat : `covered`, `automatic`, score 0,00, montant éligible **1550.00** = 1850 − franchise 300. Clauses citées **C-01** et **C-05**. |
| 2:00–2:30 | Section « Evidence and source references » | Ouvrir `ev-document-…`. Chaque citation pointe vers une preuve réellement extraite ; les identifiants ne sont pas inventés. |
| 2:30–3:00 | « Downloads » | Télécharger le JSON et la lettre. La lettre ne reprend que les conclusions validées. |
| 3:00–4:00 | Cas 002, **Run assessment** | `undetermined` + `human_review`. Devis absent : le système **ne conclut pas** et demande montant et date. Risque affiché `Unknown`, pas « faible ». |
| 4:00–5:00 | Cas 003, **Run assessment** | `undetermined` + `fraud_review`, score **0,90**. Deux signaux : écart montant, devis antérieur au sinistre. Phrase à dire : « signal d'investigation, pas une accusation ». |
| 5:00–6:00 | Cas 003, « Reassessment » | Ajouter un document ou remplacer une pièce par son SHA-256, puis **Reassess claim**. Montrer « Assessment history · before / after » : la contradiction précédente reste visible. |
| 6:00–6:30 | Cas 004 | `not_covered` + `automatic`, clause **C-02** (panne mécanique hors collision). |
| 6:30–7:30 | PDF page 5, puis `results/evaluation.json` | 4/4 couverture, 4/4 routage, 0 erreur automatique, 128 tests. Insister : 4 cas de développement, pas un jeu de validation ; 4/4 avec n=4 donne un intervalle à 95% de 39,8–100%. |

## Réponses aux questions probables

**« Où est l'IA ? »**
Extraction live optionnelle via Responses API (mode `live`, clé serveur). Le moteur de décision est volontairement déterministe : c'est lui qui garantit la traçabilité. En local, aucun appel réseau.

**« Comment empêchez-vous l'arbitre de voir les pièces brutes ? »**
`src/decision.py` ne reçoit qu'un `EvidenceStore` validé. Test dédié : le moteur fonctionne quand les pièces brutes sont indisponibles.

**« Comment détectez-vous une citation inventée ? »**
`src/models.py` recalcule la décision et rejette toute preuve ou clause citée qui n'existe pas dans le store ou dans le registre chargé. Test : `test_missing_clause_never_silently_disappears`.

**« Quels cas partent obligatoirement en revue ? »**
Preuves manquantes, faits de police absents ou contradictoires, dates/montants invalides, et tout signal de risque supporté.

**« Votre score prouve-t-il une fraude ? »**
Non. Heuristique non calibrée, 0,45 par contradiction. Sans labels de fraude adjugés, aucune précision/rappel n'est revendiquée.

**« Et les images ? »**
Enregistrées, non analysées. L'interface affiche un avertissement explicite `unsupported_vision`. VehiDE n'a pas été téléchargé.

## Plan B

- **Port occupé** : `streamlit run app.py --server.port 8602`.
- **Pas de navigateur** : `python -m scripts.evaluate` puis montrer `results/*.json` et `reports/RAPPORT_ALPHA_TECH_FINAL.pdf`.
- **Question sur un cas précis** : `results/CLM-SYN-00X.json` contient `store`, `decision`, `issues`, `history` complets.
- **App qui ne démarre pas** : `pip install -e '.[test]'` puis relancer ; les dépendances sont déclarées dans `pyproject.toml`.

## À ne pas faire

- Ne pas présenter le score 0,90 comme une fraude établie.
- Ne pas dire que les images sont analysées.
- Ne pas annoncer de métrique de fraude (précision/rappel/F1).
- Ne pas montrer le contenu de `.env`.
