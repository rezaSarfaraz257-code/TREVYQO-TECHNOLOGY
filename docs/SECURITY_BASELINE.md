# Security Baseline

This is the minimum engineering baseline, not a certification or completed security audit.

## Secrets and configuration
- Commit only safe example values in `.env.example`; never commit real credentials.
- Keep production secrets in the hosting provider's secret manager/environment.
- Fail startup in production when required secrets or unsafe settings are missing.
- Do not log passwords, access tokens, payment secrets, private customer files, or webhook signatures.

## Authentication and authorization
- Use a maintained authentication implementation and strong password hashing.
- Apply least privilege and deny access by default.
- Enforce object-level ownership checks for seller listings, orders, and deliveries.
- Protect state-changing browser requests against CSRF when cookie authentication is used.
- Rate-limit authentication, recovery, and sensitive public endpoints.

## Payments and orders
- Never store raw card numbers or CVV.
- Verify provider webhook signatures against the raw request body.
- Enforce timestamp tolerance, event deduplication, and idempotent processing.
- Reconcile internal payment state against provider records.
- Never treat a redirect/query parameter from the browser as proof of payment.

## Data and files
- Validate file type, size, and ownership; do not trust file extensions.
- Keep purchased files private and authorize each download.
- Use database constraints for uniqueness and critical invariants.
- Collect the minimum personal data required for the service.
- Define retention and deletion rules before production launch.

## Application and operations
- Set production DEBUG off; configure allowed hosts, trusted origins, secure cookies, and HTTPS.
- Use dependency pinning and automated vulnerability checks.
- Add audit events for role changes, moderation, refunds, payment state changes, and access to sensitive admin functions.
- Provide backups and test restoration; a backup that has never been restored is unverified.
- Keep error responses generic while retaining actionable server-side diagnostics.

## Incident readiness
Before launch, document how to revoke credentials, disable a payment adapter, suspend affected accounts/listings, preserve audit evidence, restore data, and notify affected users where legally required.
