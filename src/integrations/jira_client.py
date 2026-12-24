"""Mock Jira: records the tickets it would create."""


class JiraClient:
    def __init__(self):
        self.sent: list[dict] = []

    def create_ticket(self, summary: str, body: dict) -> str:
        key = f"OMS-{len(self.sent) + 1}"
        self.sent.append({"key": key, "summary": summary, "body": body})
        return key
