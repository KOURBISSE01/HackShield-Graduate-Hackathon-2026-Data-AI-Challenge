# Démonstration live (mode Gemini gratuit)

Ce guide active le mode live avec Gemini AI Studio (quota gratuit). La configuration fournie (`<your-gemini-api-key>`) a été vérifiée le 10 décembre 2026 : les quatre cas synthétiques reproduisent exactement les décisions attendues en 0,6–1,7 s par cas.

## 1. Activer la configuration Gemini

```bash
cp .env.gemini .env
```

Vérifier que `.env` contient :

```bash
LLM_TRANSPORT=chat
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
LLM_MODEL=gemini-3.5-flash-lite
API_BUDGET_USD=0.05
```

## 2. Lancer l'application

```bash
source .venv/bin/activate
python -m streamlit run app.py
```

L'interface s'ouvre sur `http://127.0.0.1:8501`.

## 3. Sélectionner un dossier et activer le live

Dans le volet gauche :

1. **Claim ID** : choisir un cas (CLM-SYN-001, 002, 003 ou 004)
2. **Mode** : sélectionner `live` (pas `local`)
3. Cliquer **Submit claim**

La décision apparaît en haut après 1–2 secondes :

- **001** : 🟢 Covered, Automatic, 1550 EUR, C-01 + C-05
- **002** : 🟠 Human review, C-03 (preuve de propriété manquante)
- **003** : 🔴 Fraud review, risque 0,90, C-04 (deux contradictions)
- **004** : 🔴 Not covered, C-02 (hors garantie)

## 4. Vérifier la traçabilité live

Chaque décision en mode live conserve sa traçabilité :

- **Cited clauses** : expanders avec le texte de chaque clause et sa source (`auto-policy-synthetic.md#L3`)
- **Condition audit** : 10 conditions avec statut (met/unmet), clause citée, blocking
- **Evidence** : section dépliante montrant l'extraction live (montant, date, zone avec citations)
- **Usage** : temps écoulé, jetons entrée/sortie, coût estimé

## 5. Réexamen en live

Après une première soumission :

1. Cocher **Reassess with new document** dans la section Reassessment
2. Téléverser un document (ex. `additional-invoice.txt` créé à la volée)
3. Cliquer **Resubmit claim**

Le moteur réexamine tous les documents (anciens + nouveau) et détecte les contradictions émergentes. Le risque de fraude s'ajuste en conséquence.

## 6. Différences observables live vs local

| Aspect | Mode local | Mode live (Gemini) |
|--------|------------|-------------------|
| Latence | < 3 ms | 0,6–1,7 s |
| Jetons | 0 (déterministe) | ~185 entrée / ~114 sortie |
| Coût | 0 | ~0,0003 USD par cas (nominal) |
| Reproductibilité | Identique à chaque run | Identique si prompt stable |
| Validation | Regex locales | Sortie JSON stricte validée |

Les décisions finales sont identiques : le moteur de décision est le même, seul le transport d'extraction change.

## 7. Quota et limites

- **Gemini AI Studio** : quota quotidien gratuit (vérifier `aistudio.google.com/apikey`)
- **Budget configuré** : 0,05 USD (borne le nombre d'appels à ~150 cas)
- **Temps d'attente** : 60 s max par extraction, 0 retry

Si le quota est épuisé, basculer en mode `local` : toutes les fonctionnalités restent disponibles, sans latence ni dépendance externe.

## 8. Vérification de bout en bout (CLI)

Sans UI, lancer les quatre cas en une passe :

```bash
python -c "
import json
from pathlib import Path
from src.intake import load_cases
from src.pipeline import run_claim
from src.api import APIConfig, ResponsesExtractor

api = ResponsesExtractor(APIConfig.from_env())
for c in load_cases(Path('data')):
    r = run_claim(c, 'live', api=api)
    print(f'{c.claim_id}: {r.decision.coverage} / {r.decision.route} / {r.decision.eligible_amount_eur} EUR / {r.decision.cited_clauses} / {r.elapsed_seconds:.2f}s')
"
```

Sortie attendue (latences variables) :

```
CLM-SYN-001: covered / automatic / 1550 / ['C-01', 'C-05'] / 1.24s
CLM-SYN-002: undetermined / human_review / None / ['C-01', 'C-03'] / 0.00s
CLM-SYN-003: undetermined / fraud_review / None / ['C-01', 'C-04'] / 0.77s
CLM-SYN-004: not_covered / automatic / None / ['C-02'] / 0.59s
```

Cas 002 en 0,00 s : aucune extraction live (formulaire déclaratif suffit pour détecter le bloqueur).

---

**Configuration vérifiée le 10 décembre 2026.** Pour une autre clé Gemini ou un autre fournisseur gratuit (Groq, OpenRouter), adapter `.env` selon le tableau du README section "Fournisseurs gratuits (transport `chat`)".
