# Secure digital delivery — Phase 3

## Security model

Digital assets are private files, not public media. The application stores them under `PRIVATE_MEDIA_ROOT`, separate from static files. The file storage backend has no public URL. API serializers never return the storage path or a file URL.

A file uploaded by a seller is quarantined in `pending_scan`. It is not listed to buyers and cannot be downloaded until the ClamAV scanner marks it `ready`. Scanner errors, timeouts, unavailable binaries, and unknown scanner exit codes fail closed: the asset remains unavailable and is eligible for a later retry. Infected assets become `rejected` and inactive.

Only approved sellers may upload files to their own digital-product listings while the listing is a draft or rejected. Each listing is limited to 10 assets; each file is limited to 50 MiB. Executables, scripts, HTML, SVG, and other active-content extensions are not accepted. Accepted extensions are an allowlist, not a claim that a file is harmless; malware scanning is still required.

Each asset receives a random storage key, original filename metadata, byte count, and SHA-256 digest. Downloads are streamed as `application/octet-stream` with attachment disposition, `nosniff`, private no-store caching, and a sandbox content policy. Download events are recorded without collecting the buyer's IP address. A buyer can download an individual asset at most 10 times per order.

## API

| Method | Path | Authentication | Purpose |
|---|---|---|---|
| POST | `/api/v1/listings/{listing_id}/assets/` | Seller | Upload one asset using multipart field `file` |
| GET | `/api/v1/listings/{listing_id}/assets/` | Listing owner | List the seller's asset metadata |
| DELETE | `/api/v1/listings/{listing_id}/assets/` | Listing owner | Soft-remove an asset using JSON `asset_id`; draft/rejected listings only |
| GET | `/api/v1/orders/{order_id}/assets/` | Paid buyer | List clean assets for the purchased digital product |
| GET | `/api/v1/orders/{order_id}/assets/{asset_id}/download/` | Paid buyer | Stream one clean asset |

Asset metadata includes UUID, original filename, size, SHA-256, scan state, and creation time. It never includes a public URL or local storage path.

A digital-product listing cannot be submitted for moderation until it has at least one active asset whose scan state is `ready`. Professional-service listings do not accept digital file attachments.

## Malware scanner operation

Install and configure ClamAV with a running `clamd` service in the worker environment. Configure `CLAMDSCAN_BINARY` if the executable is not named `clamdscan`. Run this management command from the Backend working directory on a scheduled worker:

```bash
python manage.py scan_digital_assets --limit 100
```

The command claims each asset in a short database transaction, scans it outside the transaction, and records the result in a second transaction. A stale `scanning` lease older than 15 minutes can be reclaimed after a worker crash. Scanner exit code 0 means clean; exit code 1 means infected; other codes and execution errors leave the asset pending. Do not disable this fail-closed behavior in production.

## Payment boundary

This phase does not implement a payment provider and does not add any public endpoint that can change an order to `paid`. The download API checks the server-side order state and buyer identity; merely creating an order is insufficient. Tests set the order to `paid` directly as trusted test setup to verify access control, not as a supported production workflow.

A future payment integration must verify provider signatures, bind provider transaction IDs to immutable order amount/currency, enforce webhook idempotency and replay protection, reconcile asynchronous events, and only then transition the order through a trusted server-side service. Never add a client-controlled `paid=true` field or treat a browser redirect as payment proof.

## Deployment requirements and limitations

- Set `PRIVATE_MEDIA_ROOT` to a dedicated directory outside `STATIC_ROOT` and outside any web-server public document root.
- The storage adapter supports local filesystem for development, a private S3-compatible backend for durable deployments, and a disabled fail-closed backend. Production defaults to `PRIVATE_ASSET_STORAGE_BACKEND=disabled`; the filesystem backend is rejected in production. To enable production digital delivery, configure `PRIVATE_ASSET_STORAGE_BACKEND=s3`, a dedicated private bucket, endpoint/region and least-privilege server-side credentials. The adapter disables public URLs and uses authenticated query signing internally; buyer downloads must still be authorized and streamed through Django. Do not expose a local media directory through Nginx, WhiteNoise, or a public media route.
- Run the scanner in a worker environment that can access the same private storage and database as the web process.
- Configure a bounded scheduled worker with an explicit single-flight/overlap policy to run the scan command continuously. The command has per-asset database claim/lease protection, but that does not replace scheduler-level overlap prevention or queue-age alerts. Until ClamAV is available and a file is scanned clean, downloads remain blocked.
- Add backup, retention, encryption-at-rest, storage lifecycle, malware signature update, and incident-response policies before production launch.
- The 50 MiB limit and extension allowlist are application-level controls; production ingress/body limits must be configured consistently.


## Deployment without object storage

When no durable private S3-compatible bucket is available, production defaults to `PRIVATE_ASSET_STORAGE_BACKEND=disabled`. The application starts normally, but private digital-asset upload, list, and download operations return HTTP 503 until storage is configured. This avoids both a deployment-wide outage and unsafe writes to ephemeral Render storage. Do not set the backend to `filesystem` in production.
