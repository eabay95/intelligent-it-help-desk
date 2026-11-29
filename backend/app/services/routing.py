import json
import os
import re

from app.api.schemas import Impact, Priority, Urgency

DEFAULT_TEAMS = {
    "Network": "Network Support",
    "Hardware": "Hardware Support",
    "Software": "Application Support",
    "Account Access": "Identity & Access Support",
    "Other": "General Support",
    "Unclassified": "General Support",
}
overrides = json.loads(os.getenv("TEAM_ROUTING_JSON", "{}"))
if not isinstance(overrides, dict) or any(
    category not in DEFAULT_TEAMS
    or not isinstance(team, str)
    or not team.strip()
    or len(team) > 120
    for category, team in overrides.items()
):
    raise ValueError("TEAM_ROUTING_JSON must map known categories to team names of 1–120 characters.")
TEAMS = DEFAULT_TEAMS | overrides


CLAUSE_BREAK = re.compile(r"[.!?;\n]+|\b(?:but|however)\b")
NON_ACTIVE_INCIDENT = re.compile(
    r"\b(?:drills?|simulations?|hypothetical|in case of|what if)\b"
    r"|\b(?:no|not|no longer) (?:an? |any |current(?:ly)? |widespread |company-wide )*"
    r"(?:outages?|blocked|down|offline|unavailable)\b"
    r"|\b(?:outage|incident|service) (?:is |was |has been )?(?:resolved|restored|over)\b"
)
ORGANIZATION_SCOPE = re.compile(
    r"\b(?:company[- ]wide|organi[sz]ation[- ]wide|entire (?:company|organi[sz]ation)"
    r"|all (?:employees|staff|users|departments|offices|sites|branches)|every (?:employee|user|office|site|branch)"
    r"|across (?:the )?(?:company|organi[sz]ation))\b"
)
BLOCKED_WORK = re.compile(
    r"\b(?:cannot|can't|unable to|can no longer|no longer able to)\s+"
    r"(?:work(?!\s+around\b)|do (?:my|our) work|continue working|(?:log|sign)\s*in"
    r"|(?:process|complete) (?:orders|payments|transactions))\b"
    r"|\b(?:work (?:is blocked|has stopped|cannot continue)|(?:team|staff|employees|users) (?:is|are) blocked)\b"
)
SERVICE_OUTAGE = re.compile(
    r"\b(?:outages?|(?:is|are|went|still) (?:down|offline|unavailable|unusable)|(?:down|offline|unavailable) for"
    r"|(?:cannot|can't|unable to|can no longer|no longer able to)\s+(?:access|(?:log|sign)\s*in|connect))\b"
)
BUSINESS_CRITICAL_SERVICE = re.compile(
    r"\b(?:production|checkout|payroll|payment processing|vpn|single sign[- ]on|(?:company|work) email)\b"
)
SHARED_IMPACT = re.compile(r"\b(?:entire (?:team|department)|(?:multiple|several) (?:employees|users)|customers)\b")
SERVICE_DEGRADATION = re.compile(r"\b(?:degraded|degradation|intermittent|timeouts?|disconnect(?:s|ed|ing)?)\b")
TIME_SENSITIVE = re.compile(
    r"^\s*urgent\s*:|\b(?:urgent help|time[- ]sensitive|deadline (?:is )?(?:today|tomorrow)"
    r"|(?:due|needed) (?:today|by (?:the )?end of (?:the )?day))\b"
)
CAN_WAIT = re.compile(r"\b(?:no rush|not urgent|can wait|at your convenience|whenever convenient)\b")


def initial_priority(impact: Impact | None, urgency: Urgency | None, ticket_text: str = "") -> Priority:
    organization = impact == "Organization"
    blocked = urgency == "Blocked"
    time_sensitive = False
    text = ticket_text.casefold().replace("’", "'")
    for clause in CLAUSE_BREAK.split(text):
        if NON_ACTIVE_INCIDENT.search(clause):
            continue
        broad = ORGANIZATION_SCOPE.search(clause)
        outage = SERVICE_OUTAGE.search(clause)
        work_blocked = BLOCKED_WORK.search(clause)
        if broad and (outage or work_blocked or SERVICE_DEGRADATION.search(clause)):
            organization = True
        if work_blocked or (outage and (broad or SHARED_IMPACT.search(clause) or BUSINESS_CRITICAL_SERVICE.search(clause))):
            blocked = True
        if TIME_SENSITIVE.search(clause):
            time_sensitive = True

    if organization and blocked:
        return "Critical"
    if organization or blocked or time_sensitive:
        return "High"
    if impact in (None, "Individual") and (
        (impact == "Individual" and urgency == "Routine") or CAN_WAIT.search(text)
    ):
        return "Low"
    return "Medium"
