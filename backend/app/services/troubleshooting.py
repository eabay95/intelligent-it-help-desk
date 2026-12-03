import re
from pathlib import Path
import httpx

from app.services.classifier import ML_URL, ML_TIMEOUT

KNOWLEDGE_BASE = Path(__file__).resolve().parents[1] / "knowledge_base"
VPN_TERMS = re.compile(r"\b(?:vpn|virtual private network)\b", re.IGNORECASE)
REMOTE_ACCESS = re.compile(r"\bremote[- ]access\b", re.IGNORECASE)


def find_troubleshooting_article(title: str, description: str, category: str):
    text = f"{title}\n{description}"
    vpn_mentioned = VPN_TERMS.search(text)
    network_remote_access = category == "Network" and REMOTE_ACCESS.search(text)

    if not (vpn_mentioned or network_remote_access):
        return None

    article = KNOWLEDGE_BASE / "vpn-connection.md"
    heading, body = article.read_text(encoding="utf-8").split("\n", 1)
    return {
        "source_id": article.stem,
        "source_title": heading.removeprefix("# ").strip(),
        "guidance": body.strip(),
    }

def recommend_steps(title: str, description: str, guidance: str) -> list[str] | None:
    steps = re.findall(r"^\d+\.\s+(.+)$", guidance, flags=re.MULTILINE)
    if not steps:
        return []

    try:
        response = httpx.post(
            f"{ML_URL}/recommend",
            json={"title": title, "description": description, "steps": steps},
            timeout=ML_TIMEOUT,
        )
        response.raise_for_status()
        result = response.json()
    except (httpx.HTTPError, ValueError):
        return None

    numbers = result.get("step_numbers") if isinstance(result, dict) else None
    if not isinstance(numbers, list):
        return None
    if any(type(n) is not int or not 1 <= n <= len(steps) for n in numbers):
        return None

    return [steps[n - 1] for n in dict.fromkeys(numbers)]