# Architecture de reference

## Implementation Alpha Tech

Le diagramme de reference ci-dessous reste une cible du kit, pas la description de toutes les fonctionnalites livrees. L'implementation actuelle execute sequentiellement :

```text
Streamlit (fixtures ou uploads)
  -> intake : formulaire, police, pieces validees
  -> extraction : formulaire/police structures + TXT/PDF natif local ou API compatible OpenAI (Responses ou Chat Completions)
  -> validation locale : schema, resolution des pointeurs JSON et valeurs, lignes/extraits des documents retenus
  -> EvidenceStore : coherence et agregation du risque
  -> moteur deterministe : clauses C-01..C-05 et decision a partir des seules preuves
  -> validation exacte de tous les champs de decision
  -> affichage, JSON et projet de lettre
```

Pas d'agent image/audio, d'OCR, d'orchestration parallele ni de RAG vectoriel. Les images sont signalees comme non analysees. Les regles utilisent les clauses reelles du contrat synthetique et les polices fournies ; elles n'interpretent pas un contrat quelconque.

Les echecs d'extraction restent des `Issue` transmises au moteur et a la validation. Ils empechent l'automatisation. Le score zero avec `assessment_status=incomplete` signifie manque de preuves, non risque faible. Chaque tentative live reserve son budget avant appel ; usage retourne, modele, latence et cout estime sont exportes sans cle ni contenu documentaire dans les traces API.

La reevaluation conserve les pieces originales, les liens SHA-256 de remplacement et les decisions precedentes. Des preuves contradictoires anterieures restent dans le store ; un remplacement seul ne resout pas une contradiction. Historique en memoire de session, sans persistance durable.

La provenance est verifiee avant arbitrage contre les sources originales retenues, y compris les preuves historiques reinjectees. Le moteur ne relit pas les documents. Les limites cumulees de pieces/volume et l'unicite des noms sont reappliquees a chaque reevaluation, originaux inclus. Resolution documentaire ne signifie ni authenticite ni validation semantique/juridique generale.

## Cible de reference du kit

```text
Dossier entrant
    |
    v
Validation -> Classification -> Orchestrateur deterministe
                                |        |        |
                                v        v        v
                         Image agent  PDF agent  Form/audio agent
                                \        |        /
                                 v       v       v
                              EvidenceStore
                                  |
                 +----------------+----------------+
                 v                                 v
          Raisonneur contrat                 Agregateur fraude
                 |                                 |
                 +----------------+----------------+
                                  v
                         Auditeur de coherence
                                  |
                         Arbitre aveugle
                                  |
                    Decision ou revue humaine
                                  |
                         Lettre de sortie
```

## Regle d'architecture

Le coordinateur est du code. Il determine les etapes, les retries et les etats d'erreur. Un modele de langage ne doit pas decider dynamiquement quelles etapes de controle sont necessaires.

## Frontiere EvidenceStore

Les specialistes lisent les pieces qui correspondent a leur role et ecrivent des preuves structurees. L'arbitre recoit uniquement le contenu valide de l'EvidenceStore. Le test minimal consiste a executer l'arbitre avec les pieces brutes indisponibles.

## Etats d'erreur minimaux

- `invalid_input` : dossier incomplet ou type de fichier non supporte ;
- `low_quality` : image, audio ou document inutilisable ;
- `extraction_failed` : extraction partielle ou en echec ;
- `citation_invalid` : preuve citee absente de l'EvidenceStore ;
- `needs_human_review` : ambiguite, risque eleve ou confiance insuffisante.

## Technologies possibles

Python, Pydantic, FastAPI, pytest, Next.js et TypeScript sont recommandes mais non obligatoires. LiteLLM, Transformers, Supabase et Langfuse sont des options. Une solution sans cloud est recevable si elle est reproductible.