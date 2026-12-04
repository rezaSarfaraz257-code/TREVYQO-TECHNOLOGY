# Browser E2E

Playwright runs against a disposable PostgreSQL 16 database, the real Django API, and a production-built Vite frontend. The CI job creates unique browser users plus isolated seller, buyer, organization, product, order, digital-asset and ledger fixtures. It never uses production data or credentials.

## Run locally

```sh
# Terminal 1 — disposable PostgreSQL must be available as trevyqo_e2e
cd Backend
python -m pip install -r requirements.txt
export DJANGO_DEBUG=true
export DJANGO_SECRET_KEY=qa-only-local-secret
export DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost
export DATABASE_URL=postgres://postgres:postgres@127.0.0.1:5432/trevyqo_e2e
export CORS_ALLOWED_ORIGINS=http://127.0.0.1:4173
export PRIVATE_ASSET_STORAGE_BACKEND=filesystem
export PRIVATE_MEDIA_ROOT=/tmp/trevyqo-e2e-private-media
python manage.py migrate
mkdir -p "$PRIVATE_MEDIA_ROOT"
python manage.py shell < ../scripts/qa/seed_e2e_data.py

# Terminal 2 — build and run browser suite
cd Frontend && npm install && npm run build
cd ../e2e && npm install && npx playwright install --with-deps chromium && npm test
```

CI supplies an ephemeral PostgreSQL service, backend environment, and Playwright browser automatically. Set `E2E_BASE_URL` only when targeting an already-running compatible frontend/API environment.

## Verified browser scenarios in this suite

- Public marketplace renders the seeded published product and opens its detail.
- Buyer registration, purchase initiation, missing HesabPay credential failure, and unpaid order history.
- Browser return query claiming payment success does not alter the server-side unpaid order.
- Buyer refund request state against a synthetic, balanced test-ledger fixture in desktop and mobile Chromium projects, using separate seeded buyer accounts and paid orders.
- Authorized buyer download of a ready private asset and 404 denial for an unrelated buyer.
- Seller login, received-order visibility, product draft creation, and submission for moderation.
- Organization creation, workspace creation, and cross-tenant membership IDOR denial.
- axe WCAG 2.2 AA tagged scan and narrow mobile horizontal-overflow check.

## Explicit non-claims

- The seeded paid order and balanced ledger are synthetic fixtures in a disposable database. They are not a real HesabPay payment, provider webhook, settlement, or refund.
- The browser purchase test intentionally runs without merchant credentials and verifies the safe failure path. Real HesabPay sandbox payment/refund remains an external acceptance item.
- Seller listing submission is moderation submission, not administrator publication.
- Desktop and mobile Chromium use separate seeded buyer accounts, paid orders, payment attempts and ledger entries for the refund/download journey. Each browser project exercises the mutating flow against its own disposable fixture without sharing state. A browser test remains a blocker if a mutation fails; do not mark it skipped to make CI green.
- ClamAV/EICAR, production R2/S3, live Render behavior, and production backup retention/RPO/RTO are not proven by this suite.

Playwright retains traces, screenshots, video and HTML/JUnit reports on failure. Do not place real credentials, personal data, tokens or payment information in test fixtures or artifacts.
