# VeriClaim Demo Script — 5–8 minutes

**Timezone confirmed:** GMT  
**Deadline:** December 11, 2026 at 00:00 GMT  
**Team:** Alpha Tech (Imane Wakrim, Aymane Kourbisse)  
**Branch:** BRANCH_Alpha-Tech

---

## Setup (before demo)

```bash
cd C:/Users/user/Desktop/Files/AXAHackathon-integration
. .venv/bin/activate  # or .venv/Scripts/activate on Windows
streamlit run app.py --server.address 127.0.0.1
```

Open browser to `http://127.0.0.1:8501`

---

## Introduction (30 seconds)

**"Bonjour, nous sommes l'équipe Alpha Tech. VeriClaim est un prototype de tri automatisé de sinistres automobiles qui produit des décisions traçables avec preuves vérifiables."**

**Key differentiator:** Evidence-led decision process—the arbiter never sees raw attachments, only validated structured evidence. Citations are checked before decision output.

---

## Demo Flow (4–6 minutes)

### 1. Normal case — Covered and automatic (60s)

**Case:** CLM-SYN-001  
**Expected:** Covered, automatic, €1550 eligible (€1850 - €300 deductible)

**Show:**
- Claim form: collision on 2026-11-17, declared €1850
- Attachments: damage-left-side.svg (image), repair-estimate.txt (document)
- Policy: POL-SYN-AUTO-001, collision_damage coverage, €300 deductible
- Click **Run assessment**

**Point out:**
- ✅ Coverage: covered
- ✅ Route: automatic
- ✅ Eligible amount: €1550.00 (exact decimal calculation)
- ✅ Fraud score: 0.00, assessment complete
- ✅ Evidence citations: `ev-form-incident`, `ev-policy-facts`, `ev-document-490d89f63885bc4236071b50`
- ✅ Clause citations: C-01 (collision coverage), C-05 (deductible)
- Expand evidence disclosure: show source references
  - Form evidence: `synthetic-dataset/claims.json#/incident/date`
  - Document evidence: `repair-estimate.txt#L4-L6` (line anchors)
  - Policy evidence: `synthetic-dataset/policies.json#/0`

**Download result JSON** — show complete decision structure

**Say:** "Le moteur calcule exactement 1850 moins 300, plancher à zéro. Les preuves citées sont vérifiables dans les sources retenues."

---

### 2. Missing evidence — Human review (60s)

**Case:** CLM-SYN-002  
**Expected:** Undetermined, human_review

**Show:**
- Only an image (damage-front-bumper.svg), no repair estimate
- Click **Run assessment**

**Point out:**
- ⚠️ Coverage: undetermined
- ⚠️ Route: human_review
- ⚠️ Blockers listed: "Provide a repair estimate amount", "Provide the repair estimate date"
- ⚠️ Advisory: Image recorded but not analyzed (no vision)
- ⚠️ Clause C-03 cited: evidence requirement
- Consistency: ambiguous (missing estimate_amount_eur, estimate_date)

**Say:** "Pièces manquantes : revue humaine obligatoire. L'absence de preuve ne prouve pas la fraude."

---

### 3. Contradiction — Fraud investigation (90s)

**Case:** CLM-SYN-003  
**Expected:** Undetermined, fraud_review, fraud_score 0.9

**Show:**
- Declared amount: €9800
- Repair estimate: €1850 (from repair-estimate.txt)
- Incident date: 2026-11-25 (claim form)
- Estimate date: 2026-11-18 (document, **7 days BEFORE incident**)
- Click **Run assessment**

**Point out:**
- 🚨 Route: fraud_review
- 🚨 Fraud score: 0.90 (heuristic, **not a probability**)
- 🚨 Risk signals:
  - "declared_amount vs estimate: 9800 vs 1850"
  - "estimate_date 2026-11-18 is before incident_date 2026-11-25"
- Coverage: undetermined (contradictions must be resolved)
- Clause C-04 cited: fraud/investigation clause
- **No accusation of fraud:** "Investigation required, not proof of fraud"

**Say:** "Deux contradictions détectées : montant et date. Score 0,45 par contradiction, total 0,9. Ce n'est PAS une probabilité de fraude, c'est un signal d'investigation."

**Optional:** Show reassessment
- Upload corrected estimate or use "Replace an attachment"
- Show contradiction persists in history even after replacement

---

### 4. Exclusion — Not covered (60s)

**Case:** CLM-SYN-004  
**Expected:** Not covered, automatic

**Show:**
- Incident type: mechanical_failure
- Policy: POL-SYN-AUTO-004, only third_party_liability (no collision_damage)
- Click **Run assessment**

**Point out:**
- ❌ Coverage: not_covered
- ✅ Route: automatic (clear exclusion, no ambiguity)
- ✅ Clause C-02 cited: "Mechanical failure without an insured collision is excluded"
- Explanation quotes the exclusion clause verbatim

**Say:** "Panne mécanique sans collision. Police ne couvre que la responsabilité civile. Refus automatique avec clause citée."

---

### 5. Citation validation — Invented IDs rejected (45s)

**Show in terminal or mention:**

```python
# From test_decision.py
def test_invented_citation_blocked():
    decision.cited_evidence_ids = ["ev-forged"]
    # → ValueError: Evidence ev-forged not in EvidenceStore
```

**Say:** "Le validateur rejette les identifiants inventés. Toutes les citations doivent résoudre vers une preuve existante."

---

### 6. Architecture — Arbiter blindness (45s)

**Show:**
- Open `ARCHITECTURE.md` or explain verbally

**Key points:**
1. **Intake** validates files, sizes, types
2. **Extraction** produces sourced evidence (JSON pointers, document line ranges)
3. **Validation** resolves sources, checks excerpts against retained content
4. **EvidenceStore** is the **only** input to the decision engine
5. **Engine** never accesses raw attachments—proves with offline test
6. **Validation** recalculates all decision fields, rejects mismatches

**Say:** "L'arbitre est aveugle aux pièces brutes. Test minimal : exécuter l'arbitre sans aucune pièce disponible. Les citations invalides sont rejetées avant affichage."

---

## Metrics and Verification (60s)

**Show `results/evaluation.json` or mention:**

- **Sample count:** 4 public development cases
- **Coverage accuracy:** 100%
- **Routing accuracy:** 100%
- **Automatic decision errors:** 0
- **All required clauses present:** true
- **All cited evidence IDs resolve:** true
- **Mean latency:** ~2.3 ms (local, deterministic)
- **Extraction exact match:** 6/9 (zone field retains Windows `\r`, covered by test)

**Show `results/tests.xml`:**
- **120 tests passed** (decision, pipeline, UI, evaluation)

**Say:** "Protocole : quatre cas publics, extraction locale déterministe. Ce ne sont pas des données indépendantes. Les tests couvrent pièces manquantes, contradictions, citations inventées, remplacements, historique."

---

## Limitations and Improvements (45s)

**Current limitations:**
- ❌ No vision / OCR (images recorded but not analyzed)
- ❌ No audio processing
- ❌ No VehiDE dataset used (recommended but not downloaded)
- ❌ 4 public dev cases (not held-out evaluation)
- ❌ Heuristic fraud scores (not calibrated probabilities)
- ✅ Local extraction works; live API path exists but needs Kourbix's GPT 6.1 key

**Possible improvements:**
- Frozen independent evaluation set
- Adjudicated fraud labels for precision/recall/F1
- OCR for scanned PDFs
- Vision analysis with licensed data (VehiDE)
- Persistent human review workflow
- Durable API budget and usage tracking

**Say:** "Prototype local fonctionnel. Mode live implémenté mais nécessite configuration API. Vision et OCR : hors périmètre actuel."

---

## Questions from evaluation guide (prepare answers)

### Q: Quelle partie est déterministe et quelle partie est probabiliste ?

**A:** Le moteur de décision est entièrement déterministe : clauses C-01 à C-05 chargées du contrat, règles explicites, calcul Decimal exact. L'extraction locale est déterministe (regex sur libellés connus). L'extraction live (OpenAI Responses) est probabiliste mais validée contre les sources avant décision. Les scores de fraude sont des heuristiques (0,45 par contradiction), pas des probabilités calibrées.

### Q: Comment empêchez-vous l'arbitre d'utiliser une pièce brute ?

**A:** L'interface de `decide()` accepte uniquement `EvidenceStore` et `available_clauses`. Aucun paramètre pour les pièces brutes. Test offline : `test_arbiter_works_with_attachments_unavailable` exécute le moteur sans aucun fichier accessible. La validation de provenance vérifie les sources **avant** arbitrage, pas pendant.

### Q: Comment détectez-vous une citation inventée ?

**A:** `validate_decision()` recalcule tous les champs et vérifie que chaque `cited_evidence_ids` existe dans `store.evidences`, chaque `cited_clause` dans `available_clauses`. Une citation absente lève `ValueError` avant affichage. Test : `test_invented_citation_blocked`.

### Q: Quels cas doivent obligatoirement être transmis à un humain ?

**A:** 
1. Pièce bloquante manquante ou inutilisable
2. Montant/date d'estimation manquants
3. Faits de police absents ou contradictoires
4. Risque incomplet ou inconnu (zéro incomplet ≠ faible risque établi)
5. Couverture indéterminée
6. Risque moyen ou élevé sans établissement de couverture

Routage : `fraud_review` pour signaux forts (score ≥ 0,9), `human_review` pour le reste, `automatic` uniquement si couverture établie + risque faible + aucun obstacle + confiance suffisante.

### Q: Qu'avez-vous mesuré, et quelles erreurs restent non mesurées ?

**A:** 
**Mesuré :**
- Exactitude couverture/routage sur 4 cas publics
- Résolution des citations (100%)
- Présence des clauses requises (100%)
- Latence locale (2,3 ms moyenne)
- Exact match extraction annoté (6/9)
- Erreurs automatiques (0)

**Non mesuré :**
- Généralisation (4 cas publics = dev set, pas held-out)
- Précision/rappel/F1 de fraude réelle (pas de labels adjudiqués)
- Faux positifs de revue (coût opérationnel vs risque)
- Performance sur contradictions bénignes (erreur saisie, devis corrigé)
- Robustesse sur documents non synthétiques
- Coût API réel (live non vérifié)

---

## Closing (15s)

**"Merci. Questions ?"**

**Have ready:**
- GitHub link: https://github.com/KOURBISSE01/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge
- Branch: BRANCH_Alpha-Tech
- Commit: 28b5442 (latest with verified artifacts)
- PDF report: RAPPORT_ALPHA_TECH_FINAL.pdf (13 pages)
- Contact: axahackshield.hackthon@axa.com for submission confirmation

---

## Technical Backup (if asked)

### Live API configuration

**Located in:** `.env.example` (copy to `.env`, never commit)

```bash
LLM_API_KEY=<Kourbix-owns-this>
LLM_MODEL=gpt-6.1-sol
LLM_BASE_URL=https://api.xingchiapi.com/v1
LLM_ACTOR_AUTHORIZATION=local-image-extension
API_INPUT_USD_PER_MILLION=<confirmed-rate>
API_OUTPUT_USD_PER_MILLION=<confirmed-rate>
API_BUDGET_USD=10.00
```

**Live smoke test:**
```bash
python -m scripts.live_smoke
# → results/live-smoke.json
```

### Reassessment demo (if time)

1. Run CLM-SYN-003 (contradiction)
2. Upload corrected estimate: `Montant total TTC: 9800 EUR\nDate du devis: 2026-11-26\n`
3. Click **Reassess claim**
4. Show:
   - Revision 2 created
   - Original evidence preserved in history
   - New evidence added with `replaces` link
   - Contradiction signals **persist** (original not erased)
   - Decision may change but signals remain traceable

---

## Timing Breakdown

| Section | Time |
|---------|------|
| Introduction | 0:30 |
| Case 1 (covered) | 1:00 |
| Case 2 (review) | 1:00 |
| Case 3 (fraud) | 1:30 |
| Case 4 (exclusion) | 1:00 |
| Citation validation | 0:45 |
| Architecture | 0:45 |
| Metrics | 1:00 |
| Limitations | 0:45 |
| **Total** | **~7:15** |

Add Q&A buffer to stay within 8 minutes max.

---

## Pre-Demo Checklist

- [ ] Streamlit running on localhost
- [ ] Browser open to app
- [ ] Terminal ready for showing tests/commands if needed
- [ ] `ARCHITECTURE.md`, `README.md`, PDF report accessible
- [ ] GitHub branch confirmed published
- [ ] Team emails confirmed correct
- [ ] Kourbix configured `.env` for live mode (if demoing live)
- [ ] Run `pytest -q` once to show 120 passed
- [ ] Rehearse timing (aim for 6–7 minutes to leave buffer)

---

## Notes

**What makes VeriClaim different:** Not "AI reads insurance claims" (many vendors do this). The differentiator is **evidence-controlled decision process**—the arbiter explains what blocks a claim, requests specific evidence, and shows why a reassessment changes or doesn't change the result.

**Fraud detection philosophy:** A contradiction triggers investigation, not accusation. Heuristic signals help triage, not adjudicate. Incomplete assessment with zero signals is unknown risk, not established low risk.

**Traceable decisions:** Every evidence ID and clause ID resolves to a retained source. JSON pointers for structured data, line ranges for documents. Validation happens before decision, not as post-hoc explanation.
