# External Acceptance Evidence Template

Never paste credentials, tokens, card/account data, personal data or encryption key material.

## Release identity
- Release SHA:
- Environment / region:
- Application and API URLs:
- Render service / deployment ID:
- Deployment UTC timestamp:
- Operator / independent reviewer:

## HTTPS and headers
- Certificate issuer / expiry:
- HTTPS redirect / HSTS:
- CSP / nosniff / referrer / frame headers:
- Secure, HttpOnly, SameSite cookies:
- CORS and CSRF origins:
- Evidence artifact:

## Database and recovery
- PostgreSQL version / TLS:
- Backup schedule / retention / encryption:
- Backup ID / timestamp / checksum:
- Isolated restore target:
- Restore duration:
- Application smoke / ledger integrity:
- Measured RPO / RTO:
- Evidence artifact:

## Private object storage and malware scan
- Provider / bucket identifier (no credentials):
- Public access blocked / encryption:
- Unauthorized read denied:
- Signed URL expiry / revocation:
- ClamAV version / signature freshness:
- EICAR detection and quarantine (non-production only):
- Scanner unavailable fail-closed:
- Evidence artifact:

## HesabPay sandbox
- Merchant onboarding reference:
- Webhook registration / authenticity:
- Sandbox payment provider reference, amount and currency:
- Duplicate/replay behavior:
- Sandbox refund reference and ledger reversal:
- Evidence artifact:

## Governance
- Independent security reviewer / date:
- Accounting reviewer / date:
- Product/accessibility reviewer / date:
- Operations reviewer / date:
- Open P0/P1 findings and risk owner:
- Final decision:
