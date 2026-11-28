# Product Scope — TREVYQO Marketplace

## Product outcome

Help independent creators and service providers publish legitimate digital goods or professional services, and help customers discover, purchase, and receive them through a transparent workflow.

## Primary users

- Customer: discovers an offer, places an order, follows its status, and receives the purchased deliverable.
- Seller: maintains a profile, submits offers for publication, and fulfills accepted orders.
- Moderator: reviews reports and publication requests.
- Administrator: manages platform configuration, access, disputes, and operational exceptions.

## MVP capabilities

### Identity and access
- Email-based account identity with secure password hashing.
- Explicit roles and server-side authorization.
- Account recovery designed to avoid account enumeration.
- No public self-assignment of privileged roles.

### Catalog
- Product/service categories, descriptions, pricing display, availability, and publication status.
- Draft, pending-review, published, rejected, and archived lifecycle.
- Search and filters must never expose unpublished listings to public users.

### Orders and delivery
- Server-owned order state machine; clients cannot set arbitrary statuses.
- Store amounts as integer minor units with an explicit ISO currency code. Never use floating-point arithmetic for money.
- Preserve an order snapshot of title, price, seller, and terms at purchase time.
- Delivery is represented by explicit records and access rules, not public file URLs.
- Payment confirmation must come from a verified provider event or an independently verified provider API response.

### Operations
- Moderation actions and privileged changes produce audit events.
- Admin endpoints require explicit permissions.
- Health/readiness endpoints disclose no secrets or internal configuration.

## Out of scope for MVP

- Cryptocurrency issuance or token sale.
- Exchange, order book, custody, or user-controlled private-key storage.
- Custom blockchain or smart contracts.
- Lending, yield, staking, or investment promises.
- Unverified payment rails or claims of local payment availability.
- Automated release of funds without a verified settlement and dispute policy.

## Release gates

A release is not considered production-ready until authentication, authorization, order invariants, payment callback verification, file access control, backups, monitoring, and recovery procedures are tested. A successful build alone is not a production-readiness claim.
