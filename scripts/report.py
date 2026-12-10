"""Build a factual PDF from existing evaluation and verification artifacts."""
import json
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results"


def main():
    evaluation = json.loads((OUT / "evaluation.json").read_text())
    live_path = OUT / "live-smoke.json"
    live = json.loads(live_path.read_text()) if live_path.exists() else None
    styles = getSampleStyleSheet()
    story = []

    def text(value, style="BodyText"):
        story.append(Paragraph(escape(str(value)).replace("\n", "<br/>"), styles[style]))
        story.append(Spacer(1, .2 * cm))

    def section(title, value):
        text(title, "Heading2")
        text(value)

    def table(rows):
        cells = [[Paragraph(escape(str(v)), styles["BodyText"]) for v in row] for row in rows]
        item = Table(cells, repeatRows=1, hAlign="LEFT")
        item.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                  ("LINEBELOW", (0, 0), (-1, 0), .5, colors.grey),
                                  ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
        story.append(item)
        story.append(Spacer(1, .3 * cm))

    text("VeriClaim - Alpha Tech", "Title")
    text("Rapport technique de prototype - donnees exclusivement synthetiques", "Heading2")
    table([["Equipe declaree", "Membres connus", "Identites / emails"],
           ["Alpha Tech (nom enregistre a confirmer)", "Kourbix / Imanewkm (pseudonymes du tasks.md)",
            "Non fournis. A completer par l'equipe dans la remise privee."]])
    text("Ce rapport ne vaut pas une remise complete tant que la table des membres et les informations de soumission ne sont pas confirmees.")
    section("1. Probleme et contribution", "Trier un sinistre automobile avec une justification verifiable : extraction du formulaire et du devis, rapprochement avec la police, signaux de contradictions, couverture et routage separes. Le prototype genere un projet de lettre, jamais une decision contractuelle reelle.")
    section("2. Architecture et workflow", "Intake valide -> formulaire/police structures + texte natif TXT/PDF -> extraction locale ou API compatible OpenAI (Responses ou Chat Completions) -> verification des valeurs et extraits -> EvidenceStore -> moteur deterministe aveugle aux pieces brutes -> validation exacte de la decision -> Streamlit, JSON et lettre TXT. La selection des clauses C-01..C-05 est deterministe, sans base vectorielle. Les erreurs d'extraction restent explicites et bloquent l'automatisation.")
    section("3. Donnees, sources et licences", "Les quatre dossiers publics, polices et clauses proviennent du kit HackShield : https://github.com/BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge . Le dossier sample-claim est fictif et fourni pour demonstration ; aucune licence externe supplementaire n'est supposee. VehiDE est recommande dans le kit mais n'est pas utilise ici. Aucune image externe ni donnee personnelle reelle n'a ete ajoutee.")
    section("4. Modeles, algorithmes et technologies", "Python, Pydantic, Decimal, pypdf, OpenAI SDK, Streamlit, pytest, ReportLab. Extraction locale aux libelles connus ; extraction live avec schema strict et extraits controles. Un ecart de montant ou un devis anterieur au sinistre genere un signal heuristique : 0,45 par contradiction, deux contradictions atteignent 0,9 et orientent vers fraud_review. Ce n'est pas une probabilite. Un score zero incomplet n'est pas un faible risque etabli. La confiance est une heuristique de qualite/completude, non calibree. Les faits de police sont derives des preuves contract verifiees ; absents ou contradictoires, ils bloquent l'automatisation.")
    section("5. Modifications du starter", "Ajout des modeles partages, intake protege, extracteurs TXT/PDF, client Responses borne, moteur de clauses/risque, orchestration de revisions, interface et exports, tests et scripts d'evaluation/rapport. Aucune logique par identifiant de dossier. Le moteur charge les clauses reelles du contrat synthetique. Les originaux et contradictions persistent lors d'un remplacement explicite par SHA-256.")
    section("6. Protocole experimental", evaluation["protocol"] + " Les attentes proviennent de expected-results.json et ne sont pas accessibles au moteur. Chaque dossier est execute une fois pour les mesures. Les tests couvrent entre autres pieces absentes, contradictions, franchise/zero, police expiree, citations invalides, PDF sans texte, perturbation non pertinente, mise a jour pertinente, historique et erreurs API simulees. Aucune validation independante gelee ni jeu de fraude adjudique n'a ete execute : les chiffres ne mesurent pas la generalisation.")
    xml = OUT / "tests.xml"
    if xml.exists():
        suites = list(ElementTree.parse(xml).getroot().iter("testsuite"))
        totals = {key: sum(int(s.attrib.get(key, 0)) for s in suites) for key in ("tests", "failures", "errors", "skipped")}
        text("Rapport pytest observe : " + json.dumps(totals))
    else:
        text("Rapport pytest non disponible ; aucun nombre de tests suppose.")
    rows = [["Cas", "Couverture observee", "Route observee", "Montant EUR"]]
    for row in evaluation["cases"]:
        rows.append([row["claim_id"], row["coverage"], row["route"], row["eligible_amount_eur"]])
    table(rows)
    table([["Mesure locale", "Valeur"],
           ["Nombre de cas publics", evaluation["sample_count"]],
           ["Exactitude couverture", f'{evaluation["coverage_accuracy"]:.1%}'],
           ["Exactitude routage", f'{evaluation["routing_accuracy"]:.1%}'],
           ["Taux de revue (humaine + fraude)", f'{evaluation["review_rate"]:.1%}'],
           ["Clauses requises toutes presentes", evaluation["all_required_clauses_present"]],
           ["Citations preuves toutes resolues", evaluation["all_cited_evidence_ids_resolve"]],
           ["Latence moyenne locale (s)", f'{evaluation["mean_latency_seconds"]:.6f}'],
           ["P95 local (rang le plus proche, n=4)", f'{evaluation["p95_latency_seconds"]:.6f}'],
           ["Cout API local USD", evaluation["api_cost_usd"]]])
    text("Resolution documentaire : " + json.dumps(evaluation["source_grounding"], ensure_ascii=False))
    text("Extraction annotee : " + json.dumps(evaluation["extraction"], ensure_ascii=False))
    text("Erreurs de decisions automatiques : " + str(evaluation["automatic_decision_errors"]))
    text("Taux de dossiers avec erreur bloquante : " + str(evaluation["blocking_issue_claim_rate"]))
    text("Matrice de routage (attendu -> observe) : " + json.dumps(evaluation["route_confusion_matrix"]))
    section("7. Predictions, erreurs et faux positifs", "Les lignes ci-dessus sont les observations, non les valeurs attendues recopiees. Le cas 001 doit soustraire exactement 300 EUR de 1850 EUR ; le cas 002 illustre une revue sans accusation ; le cas 003 une contradiction justifiant investigation ; le cas 004 une panne mecanique exclue. Le nombre d'erreurs et de faux positifs de fraude reelle n'est pas identifiable sans labels adjudicates. Les ecarts benignement explicables (correction de devis, erreur de saisie) peuvent declencher une revue : cout operationnel possible, pas preuve de fraude. La resolution structurelle des citations ne prouve pas la pertinence juridique de chaque preuve.")
    section("8. Verification live et cout", "Un appel reussi prouve l'acces au modele a l'instant du test, pas le solde du compte, ni ses plafonds futurs. Les pannes/refus/quotas des tests pytest sont simules, pas des incidents fournisseur observes. Le budget est par processus et se reinitialise au redemarrage ; les tarifs sont configures explicitement, sans reduction de cache.")
    if live:
        text("Artefact de controle disponible, pas une preuve de succes sur la configuration actuelle. Seuls les appels avec usage retourne et statut completed prouvent une generation. Le catalogue /models ne suffit pas.")
        coverage = live["decision"].get("coverage") or live["decision"].get("coverage_decision")
        table([["Champ live observe", "Valeur"], ["Mode", live["mode"]],
               ["Couverture / route", f"{coverage} / {live['decision']['route']}"],
               ["Latence totale s", live["elapsed_seconds"]],
               ["Codes d'erreur", ", ".join(i["code"] for i in live["issues"])]])
        for usage in live["usage"]:
            text(json.dumps(usage, ensure_ascii=False))
    else:
        text("Aucun artefact live disponible : aucun succes API revendique.")
    section("9. Limites et difficultes", "Deux types traites : formulaire et document natif, avec police structuree. Pas de vision, OCR, audio, entrainement, estimation de cout photo, persistance durable ni validation d'authenticite. Un PDF scanne necessite une revue. Les pointeurs JSON, valeurs et extraits sont verifies contre les sources retenues avant arbitrage ; les devis sont ancres dans les lignes du texte extrait. Cela ne garantit ni authenticite, ni pertinence semantique du nombre choisi par le LLM. La classification mechanical_failure suppose une panne sans collision telle que declaree dans les donnees ; le recit n'est pas classe semantiquement. L'annotation d'extraction ne porte que sur un document unique reutilise : ce n'est pas une evaluation generale.")
    section("10. Ameliorations et remise", "Etapes possibles apres ce prototype : evaluation independante gelee, labels de fraude adjudicates, mesure des faux positifs de revue, lien documentaire aux entites du sinistre, OCR/vision avec donnees licenciees, validation humaine persistante et budget fournisseur durable. Avant remise : completer les identites autorisees, faire relire les regles par l'equipe, publier les sources/resultats/PDF dans le fork sur BRANCH_Alpha-Tech si c'est le nom exact enregistre. Les emails demandent le 11 decembre a minuit ; confirmer le fuseau avec l'organisateur. Aucun push ni depot de rapport n'est implique par sa generation.")
    SimpleDocTemplate(str(OUT / "report.pdf"), pagesize=(21 * cm, 29.7 * cm),
                      leftMargin=1.6 * cm, rightMargin=1.6 * cm).build(story)
    print("Generated results/report.pdf from observed artifacts")


if __name__ == "__main__":
    main()
