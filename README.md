# VeriClaim - Alpha Tech

Prototype de tri de sinistres automobiles : formulaire JSON + devis TXT/PDF natif + police synthétique. Deux modes explicites : extraction locale déterministe, ou extraction documentaire réelle par API compatible OpenAI (Responses ou Chat Completions). Le moteur de décision ne reçoit que les preuves structurées. Aucun résultat ne constitue une décision réelle d'assurance.

## Installation et lancement

Python 3.11 ou plus récent :

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
streamlit run app.py --server.address 127.0.0.1
```
Sous Windows PowerShell, activer avec `.\.venv\Scripts\Activate.ps1` à la place de `. .venv/bin/activate`, puis utiliser `python -m streamlit run app.py --server.address 127.0.0.1`.


Dans Streamlit, sélectionner un des quatre dossiers fournis et cliquer **Run assessment**. Les fichiers ne sont pas transmis au fournisseur en mode local. L’interface permet aussi de téléverser un formulaire JSON au format des fichiers `data/synthetic-dataset/claims.json` ou `data/sample-claim/claim.json` ; sélectionner un objet, pas la liste complète. Joindre séparément les documents : leurs chemins JSON ne sont jamais ouverts sur le serveur. Une police embarquée est acceptée ; sinon `policy_id` est recherché dans les polices synthétiques fournies. Si le formulaire déclare un `policy_id` différent de celui de la police embarquée, la décision est bloquée en revue humaine. Dates/garanties manquantes ne sont pas inventées.

## Extraction live : OpenAI ou proxy compatible

Copier `.env.example` vers `.env`, puis renseigner la clé **uniquement dans ce fichier local**. Ne pas écraser un `.env` existant. Les variables d’environnement ont priorité. Choisir explicitement le mode live dans l’interface. Le serveur charge le fichier `.env` à la racine du dépôt.

- `LLM_API_KEY`, `LLM_MODEL` : clé serveur et modèle demandé.
- `LLM_BASE_URL` : endpoint HTTPS explicite, par défaut `https://api.openai.com/v1`. Pour la configuration Xingchi fournie : `https://api.xingchiapi.com/v1`, modèle `gpt-6.1-sol`.
- `LLM_ACTOR_AUTHORIZATION` : header optionnel `x-openai-actor-authorization` ; valeur fournie pour Xingchi : `local-image-extension`. La clé `LLM_API_KEY` est envoyée comme Bearer au fournisseur choisi, pas au domaine OpenAI officiel.
- `API_INPUT_USD_PER_MILLION`, `API_OUTPUT_USD_PER_MILLION` : tarifs du fournisseur et du modèle exacts. Les prix OpenAI ne s'appliquent pas automatiquement à Xingchi. Sans tarifs confirmés, laisser ces champs vides : les inférences payantes sont bloquées plutôt que de prétendre respecter un budget financier fictif.
- `API_BUDGET_USD` : budget applicatif partagé entre sessions pendant la durée du processus. **Redémarrer le serveur réinitialise ce budget** ; ce n’est pas un plafond de facturation du compte.
- `API_TIMEOUT_SECONDS` : 1–60 s par tentative ; `API_MAX_RETRIES` : 0–2 ; retries SDK désactivés.
- `API_MAX_OUTPUT_TOKENS` : 256–4096 ; `API_REASONING_EFFORT` : `none`, `low`, `medium`, `high` (selon modèle).

La réservation conservatrice par tentative utilise les octets du texte + marge de prompt/schéma et le maximum de sortie. L’usage retourné ajuste le coût ; une tentative sans usage conserve sa réservation. Vérifier les plafonds de dépenses et quotas dans le compte fournisseur : le prototype ne lit pas les paramètres de facturation. Aucun changement silencieux de modèle ni repli local après échec live. Les documents transmis doivent être synthétiques ou autorisés. `store=False` est envoyé ; ce paramètre ne garantit pas à lui seul l’absence de toute rétention fournisseur.

Xingchi est un fournisseur tiers : le token et les documents live lui sont transmis. Le TOML fourni est une configuration de client, pas un fichier directement lu par cette application Python. `wire_api=responses` correspond à l'API déjà utilisée ; `review_model`, `web_search`, les fonctions image et les permissions sandbox ne sont pas nécessaires à l'extraction et ne sont pas activés implicitement. Le catalogue `/models` peut vérifier l'authentification et la présence d'un modèle, mais pas garantir son accès en génération ni ses prix.

**État vérifié le 9 décembre 2026 (fournisseur Xingchi).** `GET /models` répond 200 avec `gpt-6.1-sol`, mais `POST /responses` répond `403 client_not_allowed` : ce proxy refuse les clients SDK directs. **Ce fournisseur n'est donc pas exploitable ici** sans changement de sa politique ; les métriques de `results/evaluation.json` utilisent uniquement l'extraction locale déterministe. Le contrôle Gemini séparé est décrit ci-dessous.

### Fournisseurs gratuits (transport `chat`)

Le mode live supporte deux transports. `LLM_TRANSPORT=responses` utilise l'API Responses ; `LLM_TRANSPORT=chat` utilise `/chat/completions` avec sortie JSON stricte (`json_schema`, `strict: true`). Les offres gratuites qui exposent une API compatible OpenAI passent par `chat` :

| Fournisseur | `LLM_BASE_URL` | Exemple de modèle | Gratuité |
| --- | --- | --- | --- |
| Google AI Studio | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-3.5-flash-lite` | Quota gratuit quotidien |
| Groq | `https://api.groq.com/openai/v1` | `openai/gpt-oss-20b` | Quota gratuit, sortie structurée stricte |
| OpenRouter | `https://openrouter.ai/api/v1` | modèles `:free` | Selon l'offre du modèle |

Configuration minimale (Gemini, clé créée sur `aistudio.google.com/apikey`) :

```sh
LLM_TRANSPORT=chat
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
LLM_MODEL=gemini-3.5-flash-lite
LLM_API_KEY=<clé locale, jamais commitée>
API_INPUT_USD_PER_MILLION=0.000001
API_OUTPUT_USD_PER_MILLION=0.000001
API_BUDGET_USD=0.01
```

Les tarifs doivent être strictement positifs pour que le garde-fou de budget s'active. Une valeur nominale sur une offre gratuite n'est ni un tarif confirmé ni un plafond de facturation : les tarifs ci-dessus ne protègent pas contre une facturation réelle. Vérifier le quota gratuit et les plafonds du compte fournisseur ; sur une offre payante, renseigner les tarifs réels du modèle. `API_BUDGET_USD` est un budget estimatif par processus, réinitialisé au redémarrage, pas une limite fixe du nombre d'appels.

**Enregistrement Gemini fourni par l'équipe.** `results/live-smoke.json` contient un résultat `live` réussi pour le cas 001, transport `chat`, modèle retourné `gemini-3.5-flash-lite`, 185/114 jetons entrée/sortie, environ 1,23 s et montant éligible `1550.00`. Ce fichier n'est pas horodaté et ne prouve ni les quatre cas en live ni l'accès actuel au fournisseur. Les coûts calculés avec des tarifs nominaux ne sont pas une facture. Le prompt exige la ligne source complète avec son libellé ; sinon le validateur rejette l'extraction (`extraction_failed`) et route en revue humaine.

Deux limites à connaître : `chat` dépend du support `json_schema` strict du fournisseur (Groq le garantit sur `gpt-oss-20b`/`120b` ; Gemini l'accepte en mode compatible), et une réponse non conforme est rejetée comme `api_invalid_output` puis orientée en revue humaine — jamais acceptée en silence. Le transport `chat` est couvert par des tests hors ligne et par un test contre un serveur HTTP local ; aucun appel payant n'est effectué par la suite de tests.

```sh
python -m scripts.live_smoke
```

Ce contrôle fait un vrai appel sur le premier cas synthétique, écrit `results/live-smoke.json`, et échoue si l’extraction n’aboutit pas. Il expose modèle retourné, jetons, latence et estimation de coût, jamais la clé. Il prouve l’accès au modèle à cet instant, pas le solde ou les quotas futurs. Les tests automatisés d’erreurs API sont simulés et étiquetés comme tels ; ils ne prouvent pas une panne réelle du fournisseur.

## Vérification et résultats reproductibles

```sh
python -m pytest -q tests/test_decision.py tests/test_pipeline.py tests/test_ui.py tests/test_evaluate.py --junitxml=results/tests.xml
python -m scripts.evaluate
```

`results/evaluation.json` contient les mesures locales et chaque résultat détaillé : couverture/routage, matrice de routage, erreurs automatiques, taux de dossiers bloqués, résolution documentaire et exact match des champs annotés dans `data/synthetic-dataset/extraction-labels.json`. `results/example-decision.json` est la sortie complète du premier cas fourni. L'annotation porte sur un seul devis réutilisé : le nombre de champs n'est pas un nombre de documents indépendants. `python -m scripts.report` produit un PDF de synthèse local (non versionné) à partir des mesures existantes, du résultat live s'il existe et du rapport pytest ; la remise écrite est dans `reports/`. Compléter les identités autorisées avant remise privée. Les quatre cas publics sont des cas de développement, **pas un jeu indépendant**. Aucune précision/rappel/F1 de fraude n'est revendiquée sans labels de fraude établis.

## Résultat et traçabilité

L’export JSON contient `store`, `decision`, `issues`, `mode`, `usage`, `elapsed_seconds`, `revision`, `history`.

| Champ décision | Interprétation |
| --- | --- |
| `coverage` | `covered`, `not_covered` ou `undetermined` |
| `route` | `automatic`, `human_review` ou `fraud_review` |
| `fraud_risk`, `fraud_score`, `fraud_signals` | `low`/`medium`/`high`/`unknown` et heuristique expliquée, pas probabilité de fraude |
| `assessment_status` | `complete` ou `incomplete` ; zéro incomplet ne signifie pas risque faible |
| `eligible_amount_eur` | Chaîne décimale exacte ; `null` hors acceptation établie |
| `citations`, `cited_evidence_ids`, `cited_clauses` | Identifiants existants des preuves et clauses réellement chargées |
| `clause_sources`, `policy_source_ref` | Références `fichier#Lx` des clauses et de la police utilisées |
| `conditions`, `blockers`, `evidence_requests` | Conditions évaluées, obstacles et pièces requises |
| `confidence` | Heuristique de qualité/completude, non calibrée |
| `explanation`, `next_evidence_request`, `needs_human_review` | Justification, prochaine pièce demandée et routage |

Les preuves structurées référencent le formulaire et la police d'origine retenus en mémoire. Avant arbitrage, les pointeurs JSON et leurs valeurs sont résolus, les extraits documentaires sont vérifiés dans leurs plages de lignes et les valeurs extraites sont contrôlées. Cette validation couvre aussi les preuves historiques réintroduites. Le moteur reste aveugle aux pièces brutes ; son contrôle de syntaxe des références n'est pas présenté comme une résolution documentaire. Le type `pdf` du contrat starter sert aux preuves documentaires TXT et PDF. La validation finale recalcule tous les champs de décision, y compris explication et demandes. Aucun de ces contrôles ne prouve l'authenticité du dossier ni une interprétation juridique générale.

## Réévaluation

Après un premier résultat, ajouter une pièce ou choisir explicitement le document remplacé. Les originaux sont retenus dans le dossier, le lien de remplacement est le SHA-256, et l’historique conserve le résultat précédent. Une contradiction constatée ne disparaît pas par simple remplacement : les preuves contradictoires et le besoin de revue persistent. Les cycles et remplacements concurrents d’un même original sont refusés. L’historique est en mémoire de session : aucun stockage durable ni workflow d’approbation humaine implémenté.

## Règles et limites

- Règles des clauses synthétiques C-01 à C-05 ; sélection déterministe des clauses, **pas de RAG vectoriel** ni interprétation arbitraire de contrats.
- Un écart montant déclaré/devis ou un devis antérieur au sinistre déclenche une investigation. Une contradiction vaut 0,45 ; deux contradictions valent 0,9 et orientent vers `fraud_review`. Un risque incomplet ou un défaut d’extraction bloquant oriente vers un humain. La police (période, garanties, franchise) est dérivée uniquement des preuves `contract` vérifiées : des faits de police absents ou contradictoires bloquent l’automatisation.
- Montant couvert : `max(0, devis - franchise)` avec Decimal. La classification formulaire `mechanical_failure` est prise comme déclaration explicite d’une panne sans collision, selon les cas fournis ; pas de classification sémantique générale du récit.
- Extraction locale : champs EUR et dates ISO aux libellés fournis. Les extraits live doivent contenir les valeurs ; cela ne prouve pas la pertinence juridique/visuelle de ces valeurs.
- Maximum 20 pièces retenues, 10 MiB par pièce, 30 MiB au total, au chargement **et après chaque ajout/remplacement** ; noms uniques pour éviter les références ambiguës. Les originaux remplacés comptent dans ces limites. Formulaire JSON : 1 MiB. PDF natif : 20 pages et 20 000 caractères. Pièces en mémoire, aucun chemin téléversé exécuté ou ouvert. Usage local sur dossiers synthétiques, pas service public multi-utilisateur durci.
- Images enregistrées mais **non analysées**. Pas de vision VehiDE, pas d’OCR des scans, pas d’audio, d’entraînement ni d’estimation photo de réparation. Formulaire + document constituent les deux types traités.
- Les noms de fichiers et leurs métadonnées sont affichés/exportés : ne pas y mettre de données personnelles. Pas de journalisation du contenu dans les traces API ; l’EvidenceStore exporté contient volontairement les extraits du dossier synthétique.

## Démonstration (5–8 min)

1. Cas 001 : preuves, C-01/C-05, calcul exact, export JSON et lettre à valider.
2. Cas 002 : absence du devis, risque incomplet, C-03 ; ajouter un devis daté cohérent et réévaluer.
3. Cas 003 : écarts temporel/financier, C-04, aucune accusation ; remplacer le devis et montrer la contradiction conservée.
4. Cas 004 : exclusion C-02. Montrer les tests de citation inventée et une limite observée (PDF sans texte / image non analysée).
5. Si accès fournisseur disponible, lancer le contrôle live ; sinon afficher explicitement l’enregistrement daté, jamais comme inférence en direct.

## Données et remise

Rapports écrits (FR + EN) et sources LaTeX : [`reports/`](reports/README.md).

Sources : [kit officiel HackShield](https://github.com/BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge), `data/sample-claim`, `data/synthetic-dataset`. Données fictives fournies pour démonstration. VehiDE n’a été ni téléchargé ni utilisé ; aucune revendication de performance visuelle. Technologies : Python, Pydantic, pypdf, OpenAI SDK, Streamlit, pytest, ReportLab.

Les emails organisateurs priment sur les anciennes consignes centrales : fork partagé, branche **`BRANCH_Alpha-Tech` si Alpha Tech est exactement le nom enregistré**, remplacement des espaces par des tirets ; pas de demande d’accès au dépôt central. Date indiquée dans l’email : 11 décembre à minuit ; fuseau à confirmer auprès de `axahackshield.hackthon@axa.com`. Les branches de développement ne remplacent pas la branche de remise. Aucun push n’est effectué par les commandes ci-dessus.
