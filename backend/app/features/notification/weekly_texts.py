"""The weekly review's texts (``weekly.py``), in French and in English.

A review reads at leisure, once a week: where the parc stands against a week
ago, what happened in between, then what waits for the reader. Both languages
are pinned by ``tests/test_mail_languages.py``.
"""

from collections.abc import Callable
from dataclasses import dataclass

from app.features.user.models import Language

# The figures of the review, as the photo of the parc names them
# (``trend.snapshot``), in the order the mail prints them.
FIGURES: tuple[str, ...] = (
    "total",
    "with_active_threats",
    "machines_with_alerts",
    "machines_noncompliant",
    "machines_maintenance_overdue",
    "open_checks",
)


@dataclass(frozen=True)
class WeeklyTexts:
    subject: Callable[[str, str], str]
    # (first day, last day), both « dd/mm »
    lead: Callable[[str, str], str]
    # --- the parc against a week ago
    title_week: str
    title_since: Callable[[str], str]
    figures: dict[str, str]
    # Label and value of a row: French puts a space before the colon.
    row: Callable[[str, str], str]
    # --- what happened
    title_activity: str
    detections: Callable[[int], str]
    alerts_opened: Callable[[int], str]
    alerts_resolved: Callable[[int], str]
    new_machines: Callable[[int], str]
    checks_closed: Callable[[int], str]
    quiet_week: str
    footer: str


FR = WeeklyTexts(
    subject=lambda project, date: f"{project} — bilan de la semaine au {date}",
    lead=lambda first, last: f"Bilan de la semaine du {first} au {last}.",
    title_week="LE PARC EN UNE SEMAINE",
    title_since=lambda day: f"LE PARC DEPUIS LE {day}",
    figures={
        "total": "Postes enregistrés",
        "with_active_threats": "Postes avec une menace active",
        "machines_with_alerts": "Postes avec une alerte ouverte",
        "machines_noncompliant": "Postes non conformes",
        "machines_maintenance_overdue": "Postes en retard de maintenance",
        "open_checks": "Postes avec une vérification ouverte",
    },
    row=lambda label, value: f"  {label} : {value}",
    title_activity="CE QUI S'EST PASSÉ",
    detections=lambda n: f"  Détections enregistrées : {n}",
    alerts_opened=lambda n: f"  Alertes ouvertes : {n}",
    alerts_resolved=lambda n: f"  Alertes résolues : {n}",
    new_machines=lambda n: f"  Nouveaux postes enregistrés : {n}",
    checks_closed=lambda n: f"  Vérifications clôturées : {n}",
    quiet_week="  Aucun événement cette semaine.",
    footer=(
        "Vous recevez ce bilan chaque semaine parce que vous suivez le parc ou "
        "êtes responsable de la maintenance de salles ou de postes. Réglez vos "
        "e-mails dans la console, page « Mon compte »."
    ),
)

EN = WeeklyTexts(
    subject=lambda project, date: f"{project} — the week in review on {date}",
    lead=lambda first, last: f"The week in review, from {first} to {last}.",
    title_week="THE FLEET OVER A WEEK",
    title_since=lambda day: f"THE FLEET SINCE {day}",
    figures={
        "total": "Computers registered",
        "with_active_threats": "Computers with an active threat",
        "machines_with_alerts": "Computers with an open alert",
        "machines_noncompliant": "Non-compliant computers",
        "machines_maintenance_overdue": "Computers overdue for maintenance",
        "open_checks": "Computers with an open check",
    },
    row=lambda label, value: f"  {label}: {value}",
    title_activity="WHAT HAPPENED",
    detections=lambda n: f"  Detections recorded: {n}",
    alerts_opened=lambda n: f"  Alerts opened: {n}",
    alerts_resolved=lambda n: f"  Alerts resolved: {n}",
    new_machines=lambda n: f"  New computers registered: {n}",
    checks_closed=lambda n: f"  Checks closed: {n}",
    quiet_week="  Nothing happened this week.",
    footer=(
        "You receive this review every week because you follow the fleet or "
        "own the maintenance of rooms or computers. Choose your e-mails in "
        "the console, under My account."
    ),
)

TEXTS: dict[Language, WeeklyTexts] = {Language.FR: FR, Language.EN: EN}
