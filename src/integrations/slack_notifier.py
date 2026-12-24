"""Mock Slack: records the cards it would post."""


class SlackNotifier:
    def __init__(self):
        self.sent: list[dict] = []

    def send(self, card: dict) -> None:
        self.sent.append(card)
