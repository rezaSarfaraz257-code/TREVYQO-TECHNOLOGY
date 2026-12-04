export interface Category {
  id: number;
  name: string;
  slug: string;
  description: string;
}

export interface Listing {
  id: number;
  title: string;
  slug: string;
  summary: string;
  description: string;
  kind: "digital_product" | "professional_service";
  price_minor_units: number;
  currency: string;
  category: number;
  category_name: string;
  seller_name: string;
  status: string;
  created_at: string;
  published_at: string | null;
}

export type ListingOrdering = "-created_at" | "created_at" | "price_minor_units" | "-price_minor_units";

export interface Page<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface Order {
  id: string;
  listing_id: number;
  item_title: string;
  item_kind: Listing["kind"];
  seller_name: string;
  unit_price_minor_units: number;
  quantity: number;
  total_minor_units: number;
  currency: string;
  status: "awaiting_payment" | "paid" | "cancelled" | "fulfilled" | "refunded";
  created_at: string;
  updated_at: string;
}

export interface PaymentAttempt {
  id: string;
  order_id: string;
  provider: "hesabpay";
  status: "initializing" | "pending" | "succeeded" | "failed" | "expired" | "unknown" | "review_required";
  amount_minor_units: number;
  currency: string;
  checkout_url: string;
  expires_at: string | null;
  failure_code: string;
  created_at: string;
  updated_at: string;
}

export interface DigitalAsset {
  id: string;
  original_filename: string;
  size_bytes: number;
  sha256: string;
  scan_status: "pending_scan" | "scanning" | "ready" | "rejected";
  created_at: string;
}

export interface UserProfile {
  id: number;
  email: string;
  seller_profile: {
    display_name: string;
    bio: string;
    website_url: string;
    is_approved: boolean;
    created_at: string;
  };
}

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000/api/v1"
).replace(/\/$/, "");
const ACCESS_KEY = "trevyqo_access";
const REFRESH_KEY = "trevyqo_refresh";

// Keep the current tab functional when browser storage is blocked (private mode,
// embedded webviews, or restrictive privacy settings). Persistence is best-effort;
// tokens remain in memory only until the page is closed in that case.
const volatileTokens = new Map<string, string>();

function readToken(key: string): string | null {
  try {
    const stored = window.localStorage.getItem(key);
    if (stored) {
      volatileTokens.set(key, stored);
      return stored;
    }
    // Storage is available and explicitly has no credential: do not resurrect
    // a stale in-memory token that may have been cleared by another tab.
    volatileTokens.delete(key);
    return null;
  } catch {
    // Fall back to the in-memory session only when storage itself is unavailable.
    return volatileTokens.get(key) ?? null;
  }
}

function writeToken(key: string, value: string) {
  volatileTokens.set(key, value);
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Authentication remains usable for this tab, but will not survive reload.
  }
}

function removeToken(key: string) {
  volatileTokens.delete(key);
  try {
    window.localStorage.removeItem(key);
  } catch {
    // The in-memory credential is still cleared.
  }
}

export function hasSession() {
  return Boolean(readToken(ACCESS_KEY) && readToken(REFRESH_KEY));
}

let sessionGeneration = 0;
let refreshInFlight: { generation: number; promise: Promise<string | null> } | null = null;

export function clearSession() {
  sessionGeneration += 1;
  refreshInFlight = null;
  removeToken(ACCESS_KEY);
  removeToken(REFRESH_KEY);
}

function saveTokens(tokens: { access: string; refresh: string }) {
  sessionGeneration += 1;
  refreshInFlight = null;
  writeToken(ACCESS_KEY, tokens.access);
  writeToken(REFRESH_KEY, tokens.refresh);
}

function clearSessionIfCurrent(generation: number) {
  if (generation !== sessionGeneration) return;
  clearSession();
}

function refreshAccessToken(): Promise<string | null> {
  const generation = sessionGeneration;
  if (refreshInFlight?.generation === generation) return refreshInFlight.promise;

  const promise = (async () => {
    const refresh = readToken(REFRESH_KEY);
    if (!refresh) return null;
    const response = await fetch(`${API_BASE_URL}/auth/token/refresh/`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ refresh }),
    });
    if (generation !== sessionGeneration) return null;
    if (!response.ok) {
      clearSessionIfCurrent(generation);
      return null;
    }
    const payload = (await response.json()) as { access?: string; refresh?: string };
    if (generation !== sessionGeneration) return null;
    if (!payload.access) {
      clearSessionIfCurrent(generation);
      return null;
    }
    writeToken(ACCESS_KEY, payload.access);
    if (payload.refresh) writeToken(REFRESH_KEY, payload.refresh);
    return payload.access;
  })();

  refreshInFlight = { generation, promise };
  void promise.then(
    () => { if (refreshInFlight?.promise === promise) refreshInFlight = null; },
    () => { if (refreshInFlight?.promise === promise) refreshInFlight = null; },
  );
  return promise;
}

async function request<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const access = readToken(ACCESS_KEY);
  if (access) headers.set("Authorization", `Bearer ${access}`);
  let response = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
  if (response.status === 401 && retry && readToken(REFRESH_KEY)) {
    const renewed = await refreshAccessToken();
    if (renewed) {
      headers.set("Authorization", `Bearer ${renewed}`);
      response = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
    }
  }
  if (!response.ok) {
    let message = `Request failed (${response.status}).`;
    try {
      const payload = (await response.json()) as { detail?: string; code?: string; [key: string]: unknown };
      const firstMessage = Object.values(payload)
        .flatMap((value) => Array.isArray(value) ? value : [value])
        .find((value): value is string => typeof value === "string");
      message = payload.detail ?? firstMessage ?? message;
    } catch {
      // Keep the status-based message when the response is not JSON.
    }
    throw new Error(message);
  }
  if (response.status === 204) return undefined as T;
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("application/json")) return response as T;
  return (await response.json()) as T;
}

export async function getCategories(signal?: AbortSignal) {
  return request<Page<Category>>("/categories/", { signal });
}

export async function getListings(
  search: string,
  categoryId: number | null,
  page: number,
  signal?: AbortSignal,
  ordering: ListingOrdering = "-created_at",
) {
  const params = new URLSearchParams();
  if (search.trim()) params.set("search", search.trim());
  if (categoryId !== null) params.set("category", String(categoryId));
  if (page > 1) params.set("page", String(page));
  if (ordering !== "-created_at") params.set("ordering", ordering);
  return request<Page<Listing>>(`/listings/${params.size ? `?${params.toString()}` : ""}`, { signal });
}

export async function getListing(id: number) {
  return request<Listing>(`/listings/${id}/`);
}

export function formatPrice(minorUnits: number, currency: string) {
  try {
    const formatter = new Intl.NumberFormat(undefined, { style: "currency", currency });
    const fractionDigits = formatter.resolvedOptions().maximumFractionDigits ?? 2;
    return formatter.format(minorUnits / 10 ** fractionDigits);
  } catch {
    return `${minorUnits} ${currency} (minor units)`;
  }
}

export async function login(email: string, password: string) {
  const response = await request<{ access: string; refresh: string }>("/auth/token/", {
    method: "POST", body: JSON.stringify({ email, password }),
  }, false);
  saveTokens(response);
  return getMe();
}

export async function register(email: string, password: string, displayName: string) {
  await request("/auth/register/", {
    method: "POST", body: JSON.stringify({ email, password, display_name: displayName }),
  }, false);
  return login(email, password);
}

export function getMe() {
  return request<UserProfile>("/auth/me/");
}

export function getOrders() {
  return request<Page<Order>>("/orders/?role=buyer");
}

export function getPaymentAttempts(orderId: string) {
  return request<PaymentAttempt[]>(`/orders/${orderId}/payments/`);
}

export function getSellerOrders() {
  return request<Page<Order>>("/orders/?role=seller");
}

export function createOrder(listingId: number, idempotencyKey: string) {
  return request<Order>("/orders/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ listing_id: listingId }),
  });
}

export function startPayment(orderId: string, idempotencyKey: string) {
  return request<PaymentAttempt>(`/orders/${orderId}/payments/`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({}),
  });
}

export function getOrderAssets(orderId: string, signal?: AbortSignal) {
  return request<DigitalAsset[]>(`/orders/${orderId}/assets/`, { signal });
}

export async function downloadAsset(orderId: string, assetId: string, filename: string) {
  const response = await request<Response>(
    `/orders/${orderId}/assets/${assetId}/download/`,
    {},
  );
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  // Keep the object URL alive until the browser has started consuming the download.
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function getSellerListings() {
  return request<Page<Listing>>("/listings/?mine=true");
}

export function createListing(input: {
  title: string; summary: string; description: string; kind: Listing["kind"];
  price_minor_units: number; currency: string; category: number;
}) {
  return request<Listing>("/listings/", { method: "POST", body: JSON.stringify(input) });
}

export function updateListing(listingId: number, input: {
  title: string; summary: string; description: string; kind: Listing["kind"];
  price_minor_units: number; currency: string; category: number;
}) {
  return request<Listing>(`/listings/${listingId}/`, {
    method: "PATCH",
    body: JSON.stringify(input),
  });
}

export function updateSellerProfile(input: { display_name: string; bio: string; website_url: string }) {
  return request<UserProfile["seller_profile"]>("/seller/profile/", {
    method: "PATCH", body: JSON.stringify(input),
  });
}

export function uploadListingAsset(listingId: number, file: File) {
  const body = new FormData();
  body.append("file", file);
  return request<DigitalAsset>(`/listings/${listingId}/assets/`, { method: "POST", body });
}

export function getListingAssets(listingId: number) {
  return request<DigitalAsset[]>(`/listings/${listingId}/assets/`);
}

export function removeListingAsset(listingId: number, assetId: string) {
  return request<void>(`/listings/${listingId}/assets/`, {
    method: "DELETE",
    body: JSON.stringify({ asset_id: assetId }),
  });
}

export function submitListing(listingId: number) {
  return request<Listing>(`/listings/${listingId}/submit/`, { method: "POST", body: JSON.stringify({}) });
}

export function cancelOrder(orderId: string) {
  return request<Order>(`/orders/${orderId}/cancel/`, { method: "POST", body: JSON.stringify({}) });
}


export interface Organization {
  id: number;
  name: string;
  slug: string;
  role: "owner" | "admin" | "member";
  created_at: string;
}

export interface Workspace {
  id: number;
  organization: number;
  name: string;
  slug: string;
  created_at: string;
}

/** Organization endpoints currently exposed by Backend/tenancy/urls.py. */
export function getOrganizations(signal?: AbortSignal) {
  return request<Page<Organization>>("/organizations/", { signal });
}

export function createOrganization(input: { name: string; slug: string }) {
  return request<Organization>("/organizations/", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function getWorkspaces(organizationId: number, signal?: AbortSignal) {
  return request<Page<Workspace>>(
    `/workspaces/?organization=${encodeURIComponent(String(organizationId))}`,
    { signal },
  );
}

export function createWorkspace(input: { organization: number; name: string; slug: string }) {
  return request<Workspace>("/workspaces/", {
    method: "POST",
    body: JSON.stringify(input),
  });
}


export interface RefundRequest {
  id: string;
  order_id: string;
  amount_minor_units: number;
  currency: string;
  reason: string;
  status: "requested" | "approved" | "rejected";
  requested_at: string;
  reviewed_at: string | null;
  review_note: string;
  provider_refund_executed: boolean;
  execution_status: "executing" | "succeeded" | "rejected" | "unknown" | null;
  provider_refund_transaction_id: string | null;
}

export interface SellerLedgerEntry {
  id: string;
  journal_id: string;
  order_id: string;
  side: "debit" | "credit";
  amount_minor_units: number;
  currency: string;
  created_at: string;
}

export interface SellerLedgerSummary {
  currency: string;
  payable_balance_minor_units: number;
  total_credited_minor_units: number;
  total_debited_minor_units: number;
  payouts_enabled: boolean;
  entries: SellerLedgerEntry[];
}

export async function getRefundRequest(orderId: string): Promise<RefundRequest | null> {
  try {
    return await request<RefundRequest>(`/orders/${orderId}/refunds/`);
  } catch (error) {
    if (error instanceof Error && error.message === "No refund request exists.") return null;
    throw error;
  }
}

export function createRefundRequest(orderId: string, reason: string, idempotencyKey: string) {
  return request<RefundRequest>(`/orders/${orderId}/refunds/`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ reason }),
  });
}

export function getSellerLedgerSummary() {
  return request<SellerLedgerSummary>("/seller/ledger/");
}



export interface OrganizationMembership {
  id: number;
  user: number;
  role: "owner" | "admin" | "member";
  created_at: string;
}

export function getOrganizationMemberships(organizationId: number, signal?: AbortSignal) {
  return request<Page<OrganizationMembership>>(
    `/organizations/${organizationId}/memberships/`,
    { signal },
  );
}

export function updateOrganizationMembership(
  organizationId: number,
  membershipId: number,
  role: Extract<OrganizationMembership["role"], "admin" | "member">,
) {
  return request<OrganizationMembership>(
    `/organizations/${organizationId}/memberships/${membershipId}/`,
    { method: "PATCH", body: JSON.stringify({ role }) },
  );
}

export function removeOrganizationMembership(organizationId: number, membershipId: number) {
  return request<void>(
    `/organizations/${organizationId}/memberships/${membershipId}/`,
    { method: "DELETE" },
  );
}

export interface Plan {
  code: string;
  name: string;
  monthly_price_minor_units: number;
  currency: string;
  entitlements: Record<string, unknown>;
}

export interface OrganizationSubscription {
  id: number;
  plan_code: string;
  plan_name: string;
  status: "incomplete" | "trialing" | "active" | "past_due" | "suspended" | "canceled" | "expired" | string;
  current_period_end: string | null;
  created_at: string;
}

export interface SubscriptionEvent {
  id: number;
  event_type: string;
  source: string;
  from_status: string;
  to_status: string;
  from_plan_code: string | null;
  to_plan_code: string | null;
  created_at: string;
}

export interface OrganizationAuditEvent {
  id: number;
  actor_id: number | null;
  action: string;
  target_type: string;
  target_id: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export function getPlans(signal?: AbortSignal) {
  return request<Page<Plan>>("/plans/", { signal });
}

export function getOrganizationSubscription(organizationId: number, signal?: AbortSignal) {
  return request<OrganizationSubscription>(
    `/organizations/${organizationId}/subscription/`,
    { signal },
  );
}

export function getSubscriptionEvents(organizationId: number, signal?: AbortSignal) {
  return request<Page<SubscriptionEvent>>(
    `/organizations/${organizationId}/subscription/events/`,
    { signal },
  );
}

export function getOrganizationAuditEvents(organizationId: number, signal?: AbortSignal) {
  return request<Page<OrganizationAuditEvent>>(
    `/organizations/${organizationId}/audit-events/`,
    { signal },
  );
}

export function updateWorkspace(workspaceId: number, input: { name: string; slug: string }) {
  return request<Workspace>(`/workspaces/${workspaceId}/`, {
    method: "PATCH",
    body: JSON.stringify(input),
  });
}

export function deleteWorkspace(workspaceId: number) {
  return request<void>(`/workspaces/${workspaceId}/`, { method: "DELETE" });
}
