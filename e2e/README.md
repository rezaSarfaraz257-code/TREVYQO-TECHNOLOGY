# Browser E2E

This package currently provides Chromium desktop/mobile public-app smoke checks and axe accessibility baseline checks. It does NOT claim coverage of authenticated commerce journeys.

## Run
```sh
cd Frontend && npm install && npm run build
cd ../e2e && npm install && npx playwright install --with-deps chromium && npm test
```

Set E2E_BASE_URL to target an externally started disposable environment.

## Required follow-up fixtures
Add server-owned disposable fixtures and unique test identities for buyer, seller, organization owner/admin/member and unrelated tenant. Keep destructive tests isolated, use separate browser contexts, clean up, and redact tokens/cookies/payment identifiers from traces.

Still not implemented/verified: registration/login; marketplace detail; seller create/publish; purchase/payment state; buyer history; authorized downloads; seller order management; refund request/status; organization creation/switch; membership authorization and cross-tenant denial.

Use provider sandbox only. If credentials are unavailable, test adapter invalid-signature, replay, malformed-response, timeout and safe failure boundaries; report actual provider transaction as skipped, not passed.
