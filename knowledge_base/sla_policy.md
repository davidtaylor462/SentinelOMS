# Policy: incident severity and response targets

Category: ANY

Copied from section 5 of the HLFS. "Urgent" means an order not yet fully shipped whose SLA is breached or
due within 2 hours. The first matching row wins.

## Severity and response targets

| Severity | Rule | Response target |
|---|---|---|
| P1 | 10 or more orders affected, or urgent and (VIP or total of 500 or more) | 15 minutes |
| P2 | urgent, or VIP, or total of 500 or more | 1 hour |
| P3 | SLA due within 24 hours | 4 hours |
| P4 | everything else | 1 business day |
