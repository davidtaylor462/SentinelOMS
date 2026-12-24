"""Mock PagerDuty: records the pages it would raise."""


class PagerDutyClient:
    def __init__(self):
        self.sent: list[dict] = []

    def trigger(self, summary: str, severity: str) -> None:
        self.sent.append({"summary": summary, "severity": severity})
