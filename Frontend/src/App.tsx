import { useCallback, useEffect, useRef, useState, type Dispatch, type FormEvent, type SetStateAction } from "react";
import {
  clearSession, createListing, createOrder, createRefundRequest, downloadAsset, formatPrice,
  getCategories, getListingAssets, getListings, getMe, getOrderAssets, getOrders, getPaymentAttempts, getRefundRequest, getSellerLedgerSummary, getSellerOrders,
  getSellerListings, hasSession, login, register, startPayment, submitListing,
  removeListingAsset, updateListing, updateSellerProfile, uploadListingAsset,
} from "./api";
import type { Category, DigitalAsset, Listing, ListingOrdering, Order, PaymentAttempt, RefundRequest, SellerLedgerSummary, UserProfile } from "./api";
import OrganizationWorkspace from "./OrganizationWorkspace";
import ListingCard from "./features/marketplace/ListingCard";

type View = "marketplace" | "orders" | "library" | "seller" | "organizations" | "auth";
type Notice = { kind: "success" | "error" | "info"; message: string };

function messageOf(error: unknown) {
  return error instanceof Error ? error.message : "An unexpected error occurred.";
}

function refundStatusDescription(refund: RefundRequest) {
  if (refund.provider_refund_executed) return "The provider refund was executed and confirmed.";
  if (refund.execution_status === "succeeded") {
    return "The provider reports success, but the confirmation flag is inconsistent. Do not treat this order as refunded; contact support.";
  }
  if (refund.execution_status === "executing") {
    return "The approved refund is being processed by the payment provider. It is not confirmed until provider success is verified.";
  }
  if (refund.execution_status === "unknown") {
    return "The provider outcome is unknown and requires reconciliation. Do not assume the money has been returned.";
  }
  if (refund.execution_status === "rejected") {
    return "The payment provider rejected the refund execution. No refund is confirmed.";
  }
  if (refund.status === "requested") return "Your request is awaiting staff review. No money has been returned.";
  if (refund.status === "approved") return "Your request was approved for provider processing. Approval alone does not confirm that money has been returned.";
  return refund.review_note || "Your refund request was rejected.";
}

function checkoutIssue(listing: Listing) {
  if (listing.currency !== "AFN") return "HesabPay checkout currently supports AFN listings only.";
  if (listing.price_minor_units > 99999999) return "This offer exceeds the current HesabPay checkout limit of 999,999.99 AFN.";
  return null;
}

function makeIdempotencyKey() {
  return `web-${crypto.randomUUID()}`;
}

function getProviderReturnStatus() {
  const params = new URLSearchParams(window.location.search);
  const queryStatus = params.get("payment_status") ?? params.get("payment");
  if (queryStatus) return queryStatus;
  const path = window.location.pathname.toLowerCase();
  if (path.endsWith("/payment/success")) return "success";
  if (path.endsWith("/payment/failure") || path.endsWith("/payment/failed")) return "failure";
  if (path.endsWith("/payment/pending")) return "pending";
  return null;
}

export default function App() {
  const [theme, setTheme] = useState<"dark" | "light">(() => {
    try {
      return window.localStorage.getItem("trevyqo-theme") === "light" ? "light" : "dark";
    } catch {
      return "dark";
    }
  });

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      window.localStorage.setItem("trevyqo-theme", theme);
    } catch {
      // The selected theme still applies for this session when storage is unavailable.
    }
  }, [theme]);
  const [providerReturnStatus] = useState<string | null>(() => getProviderReturnStatus());
  const [view, setView] = useState<View>(() => getProviderReturnStatus() ? "orders" : "marketplace");
  const [categories, setCategories] = useState<Category[]>([]);
  const [listings, setListings] = useState<Listing[]>([]);
  const [selectedListing, setSelectedListing] = useState<Listing | null>(null);
  const [searchInput, setSearchInput] = useState("");
  const [searchTerm, setSearchTerm] = useState("");
  const [selectedCategory, setSelectedCategory] = useState<number | null>(null);
  const [ordering, setOrdering] = useState<ListingOrdering>("-created_at");
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(false);
  const [totalCount, setTotalCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const checkoutInFlightRef = useRef(new Set<number>());
  const checkoutAttemptsRef = useRef<Record<number, { orderKey: string; paymentKey: string; order?: Order }>>({});
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice | null>(() => getProviderReturnStatus()
    ? { kind: "info", message: "The payment provider redirected back to TREVYQO. This browser return is not proof of payment; refresh your order status while the signed server webhook is verified." }
    : null);
  const [user, setUser] = useState<UserProfile | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [ordersLoading, setOrdersLoading] = useState(() => Boolean(getProviderReturnStatus()));
  const [assetsByOrder, setAssetsByOrder] = useState<Record<string, DigitalAsset[]>>({});
  const [assetErrorsByOrder, setAssetErrorsByOrder] = useState<Record<string, string>>({});
  const [sellerListings, setSellerListings] = useState<Listing[]>([]);
  const [sellerListingsLoading, setSellerListingsLoading] = useState(false);
  const [sellerAssets, setSellerAssets] = useState<Record<number, DigitalAsset[]>>({});
  const [paymentAttempt, setPaymentAttempt] = useState<PaymentAttempt | null>(null);
  const [paymentAttemptsByOrder, setPaymentAttemptsByOrder] = useState<Record<string, PaymentAttempt[]>>({});
  const [paymentAttemptsLoading, setPaymentAttemptsLoading] = useState<Record<string, boolean>>({});
  const [expandedPaymentOrderId, setExpandedPaymentOrderId] = useState<string | null>(null);
  const [refundsByOrder, setRefundsByOrder] = useState<Record<string, RefundRequest | null>>({});
  const [refundErrorsByOrder, setRefundErrorsByOrder] = useState<Record<string, string>>({});
  const [refundLoading, setRefundLoading] = useState<Record<string, boolean>>({});
  const [refundBusyOrderId, setRefundBusyOrderId] = useState<string | null>(null);
  const [refundReasons, setRefundReasons] = useState<Record<string, string>>({});
  const refundRequestsInFlightRef = useRef(new Set<string>());
  const refundSubmissionsInFlightRef = useRef(new Set<string>());
  // Reuse the same key after an ambiguous network failure so a retry cannot
  // accidentally create a second refund request for the same order/reason.
  const refundIdempotencyRef = useRef<Record<string, { reason: string; key: string }>>({});
  const refundLoadedRef = useRef(new Set<string>());
  const [authMode, setAuthMode] = useState<"login" | "register">("login");
  const catalogRequestRef = useRef<AbortController | null>(null);
  const sessionGenerationRef = useRef(0);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    const generation = sessionGenerationRef.current;
    getCategories(controller.signal)
      .then((result) => { if (active) setCategories(result.results); })
      .catch((reason: unknown) => {
        if (active && !controller.signal.aborted) setError(messageOf(reason));
      });
    if (hasSession()) {
      getMe()
        .then((profile) => {
          if (active && generation === sessionGenerationRef.current) setUser(profile);
        })
        .catch((reason: unknown) => {
          // A transient network or server error must not erase a still-valid refresh session.
          // The API client clears credentials itself when the refresh endpoint rejects them.
          if (active && generation === sessionGenerationRef.current) {
            setUser(null);
            setNotice({ kind: "error", message: messageOf(reason) });
          }
        });
    }
    return () => { active = false; controller.abort(); };
  }, []);

  const loadCatalog = useCallback(async (nextPage = 1, append = false) => {
    catalogRequestRef.current?.abort();
    const controller = new AbortController();
    catalogRequestRef.current = controller;
    setLoading(true);
    setError(null);
    try {
      const result = await getListings(searchTerm, selectedCategory, nextPage, controller.signal, ordering);
      if (controller.signal.aborted) return;
      setListings((current) => append ? [...current, ...result.results] : result.results);
      setTotalCount(result.count);
      setHasMore(Boolean(result.next));
      setPage(nextPage);
    } catch (reason) {
      if (!controller.signal.aborted) setError(messageOf(reason));
    } finally {
      if (!controller.signal.aborted) setLoading(false);
      if (catalogRequestRef.current === controller) catalogRequestRef.current = null;
    }
  }, [searchTerm, selectedCategory, ordering]);

  useEffect(() => {
    catalogRequestRef.current?.abort();
    const controller = new AbortController();
    catalogRequestRef.current = controller;
    let active = true;
    getListings(searchTerm, selectedCategory, 1, controller.signal, ordering)
      .then((result) => {
        if (!active) return;
        setListings(result.results);
        setTotalCount(result.count);
        setHasMore(Boolean(result.next));
        setPage(1);
        setError(null);
      })
      .catch((reason: unknown) => {
        if (active && !controller.signal.aborted) setError(messageOf(reason));
      })
      .finally(() => {
        if (active && !controller.signal.aborted) setLoading(false);
      });
    return () => {
      active = false;
      controller.abort();
      if (catalogRequestRef.current === controller) catalogRequestRef.current = null;
    };
  }, [searchTerm, selectedCategory, ordering]);

  const refreshOrders = useCallback(async () => {
    const generation = sessionGenerationRef.current;
    setOrdersLoading(true);
    try {
      const result = await getOrders();
      if (generation !== sessionGenerationRef.current) return;
      setOrders(result.results);
      setPaymentAttemptsByOrder({});
      setExpandedPaymentOrderId(null);
      setRefundsByOrder({});
      setRefundErrorsByOrder({});
      setRefundLoading({});
      setRefundReasons({});
      refundRequestsInFlightRef.current.clear();
      refundLoadedRef.current.clear();
    } catch (reason) {
      // Preserve the last successfully loaded orders and make refresh failures visible.
      // This prevents unhandled rejections from manual refresh and checkout follow-up paths.
      if (generation === sessionGenerationRef.current) {
        setNotice({ kind: "error", message: `Unable to refresh orders: ${messageOf(reason)}` });
      }
    } finally {
      if (generation === sessionGenerationRef.current) setOrdersLoading(false);
    }
  }, []);

  async function submitRefundRequest(event: FormEvent<HTMLFormElement>, orderId: string) {
    event.preventDefault();
    const reason = (refundReasons[orderId] ?? "").trim();
    if (!reason || reason.length > 500) {
      setNotice({ kind: "error", message: "Enter a refund reason between 1 and 500 characters." });
      return;
    }
    const generation = sessionGenerationRef.current;
    if (refundSubmissionsInFlightRef.current.has(orderId)) return;
    refundSubmissionsInFlightRef.current.add(orderId);
    setRefundBusyOrderId(orderId);
    const previousAttempt = refundIdempotencyRef.current[orderId];
    const idempotencyKey = previousAttempt?.reason === reason
      ? previousAttempt.key
      : makeIdempotencyKey();
    refundIdempotencyRef.current[orderId] = { reason, key: idempotencyKey };
    try {
      const refund = await createRefundRequest(orderId, reason, idempotencyKey);
      if (generation !== sessionGenerationRef.current) return;
      delete refundIdempotencyRef.current[orderId];
      setRefundsByOrder((current) => ({ ...current, [orderId]: refund }));
      setNotice({ kind: "success", message: "Refund request submitted. This is a request for review, not confirmation that money has been returned." });
    } catch (reasonError) {
      if (generation === sessionGenerationRef.current) setNotice({ kind: "error", message: messageOf(reasonError) });
    } finally {
      refundSubmissionsInFlightRef.current.delete(orderId);
      if (generation === sessionGenerationRef.current) setRefundBusyOrderId(null);
    }
  }

  async function togglePaymentAttempts(orderId: string) {
    if (expandedPaymentOrderId === orderId) {
      setExpandedPaymentOrderId(null);
      return;
    }
    setExpandedPaymentOrderId(orderId);
    if (paymentAttemptsByOrder[orderId] || paymentAttemptsLoading[orderId]) return;
    const generation = sessionGenerationRef.current;
    setPaymentAttemptsLoading((current) => ({ ...current, [orderId]: true }));
    try {
      const attempts = await getPaymentAttempts(orderId);
      if (generation === sessionGenerationRef.current) {
        setPaymentAttemptsByOrder((current) => ({ ...current, [orderId]: attempts }));
      }
    } catch (reason) {
      if (generation === sessionGenerationRef.current) {
        setNotice({ kind: "error", message: messageOf(reason) });
      }
    } finally {
      if (generation === sessionGenerationRef.current) {
        setPaymentAttemptsLoading((current) => ({ ...current, [orderId]: false }));
      }
    }
  }

  useEffect(() => {
    if (view !== "orders") return;
    const generation = sessionGenerationRef.current;
    orders.filter((order) => order.status === "paid" || order.status === "fulfilled")
      .forEach((order) => {
        if (refundLoadedRef.current.has(order.id) || refundRequestsInFlightRef.current.has(order.id)) return;
        refundRequestsInFlightRef.current.add(order.id);
        setRefundLoading((current) => ({ ...current, [order.id]: true }));
        void getRefundRequest(order.id)
          .then((refund) => {
            if (generation === sessionGenerationRef.current) {
              setRefundsByOrder((current) => ({ ...current, [order.id]: refund }));
            }
          })
          .catch((reason: unknown) => {
            if (generation === sessionGenerationRef.current) {
              setRefundsByOrder((current) => ({ ...current, [order.id]: null }));
              setRefundErrorsByOrder((current) => ({ ...current, [order.id]: messageOf(reason) }));
            }
          })
          .finally(() => {
            refundRequestsInFlightRef.current.delete(order.id);
            refundLoadedRef.current.add(order.id);
            if (generation === sessionGenerationRef.current) {
              setRefundLoading((current) => ({ ...current, [order.id]: false }));
            }
          });
      });
  }, [view, orders]);

  useEffect(() => {
    let active = true;
    const generation = sessionGenerationRef.current;
    const isCurrentSession = () => active && generation === sessionGenerationRef.current;
    if (view === "orders" || view === "library") {
      getOrders()
        .then((result) => { if (isCurrentSession()) setOrders(result.results); })
        .catch((reason: unknown) => {
          if (isCurrentSession()) setNotice({ kind: "error", message: messageOf(reason) });
        })
        .finally(() => { if (isCurrentSession()) setOrdersLoading(false); });
    }
    if (view === "seller") {
      getSellerListings()
        .then((result) => { if (isCurrentSession()) setSellerListings(result.results); })
        .catch((reason: unknown) => {
          if (isCurrentSession()) setNotice({ kind: "error", message: messageOf(reason) });
        })
        .finally(() => { if (isCurrentSession()) setSellerListingsLoading(false); });
    }
    return () => { active = false; };
  }, [view]);

  useEffect(() => {
    if (view !== "library") return;
    let active = true;
    const controller = new AbortController();
    const pendingOrders = orders.filter((order) =>
      (order.status === "paid" || order.status === "fulfilled") &&
      order.item_kind === "digital_product" &&
      !assetsByOrder[order.id] &&
      !assetErrorsByOrder[order.id]
    );
    if (pendingOrders.length === 0) {
      return () => { active = false; controller.abort(); };
    }
    void Promise.all(pendingOrders.map(async (order) => {
      try {
        return { orderId: order.id, assets: await getOrderAssets(order.id, controller.signal), error: null as string | null };
      } catch (reason) {
        return {
          orderId: order.id,
          assets: null,
          error: controller.signal.aborted ? null : messageOf(reason),
        };
      }
    })).then((results) => {
      if (!active || controller.signal.aborted) return;
      setAssetsByOrder((current) => {
        const next = { ...current };
        results.forEach((result) => {
          if (result.assets !== null) next[result.orderId] = result.assets;
        });
        return next;
      });
      setAssetErrorsByOrder((current) => {
        const next = { ...current };
        results.forEach((result) => {
          if (result.error) next[result.orderId] = result.error;
          else delete next[result.orderId];
        });
        return next;
      });
    });
    return () => {
      active = false;
      controller.abort();
    };
  }, [view, orders, assetsByOrder, assetErrorsByOrder]);

  useEffect(() => {
    const timeoutId = window.setTimeout(() => {
      setSearchTerm((current) => {
        const next = searchInput.trim();
        if (current !== next) setLoading(true);
        return next;
      });
    }, 300);
    return () => window.clearTimeout(timeoutId);
  }, [searchInput]);

  function submitSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    setSearchTerm(searchInput.trim());
  }

  async function handleAuth(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "").trim();
    const password = String(form.get("password") ?? "");
    const displayName = String(form.get("display_name") ?? "").trim();
    setBusy(true);
    setNotice(null);
    try {
      const profile = authMode === "register"
        ? await register(email, password, displayName)
        : await login(email, password);
      setUser(profile);
      setView("marketplace");
      setNotice({ kind: "success", message: "You are signed in. Seller publishing remains subject to approval." });
    } catch (reason) {
      setNotice({ kind: "error", message: messageOf(reason) });
    } finally {
      setBusy(false);
    }
  }

  async function buyListing(listing: Listing) {
    const checkoutBlocker = checkoutIssue(listing);
    if (checkoutBlocker) {
      setNotice({ kind: "info", message: checkoutBlocker });
      return;
    }
    if (!user) {
      setSelectedListing(listing);
      setView("auth");
      setNotice({ kind: "info", message: "Sign in or create an account before placing an order." });
      return;
    }
    if (checkoutInFlightRef.current.has(listing.id)) return;
    checkoutInFlightRef.current.add(listing.id);
    setBusy(true);
    setNotice(null);
    try {
      const checkout = checkoutAttemptsRef.current[listing.id] ?? {
        orderKey: makeIdempotencyKey(),
        paymentKey: makeIdempotencyKey(),
      };
      checkoutAttemptsRef.current[listing.id] = checkout;
      const order = checkout.order ?? await createOrder(listing.id, checkout.orderKey);
      // Retain the created order and both idempotency keys if a later network
      // request fails. A retry resumes this checkout instead of creating a
      // second order or payment attempt.
      checkoutAttemptsRef.current[listing.id] = { ...checkout, order };
      if (order.status !== "awaiting_payment") {
        delete checkoutAttemptsRef.current[listing.id];
        setNotice({ kind: "info", message: `Order ${order.id} already exists with status: ${order.status}.` });
        await refreshOrders();
        setOrdersLoading(true);
        setView("orders");
        return;
      }
      const attempt = await startPayment(order.id, checkout.paymentKey);
      setPaymentAttempt(attempt);
      if (attempt.checkout_url && attempt.status === "pending") {
        delete checkoutAttemptsRef.current[listing.id];
        setNotice({ kind: "info", message: "Payment session created. Complete payment on the official HesabPay checkout page; this site will not mark an order paid from a browser redirect." });
        window.location.assign(attempt.checkout_url);
      } else {
        setNotice({ kind: "info", message: `Payment status: ${attempt.status}. Do not retry while the outcome is unresolved. Check your orders for verified status.` });
        setOrdersLoading(true);
        setView("orders");
      }
    } catch (reason) {
      setNotice({ kind: "error", message: messageOf(reason) });
    } finally {
      checkoutInFlightRef.current.delete(listing.id);
      setBusy(false);
    }
  }

  function openLibrary() {
    setAssetsByOrder({});
    setOrdersLoading(true);
    setView("library");
  }

  function signOut() {
    sessionGenerationRef.current += 1;
    checkoutInFlightRef.current.clear();
    checkoutAttemptsRef.current = {};
    clearSession();
    setUser(null);
    setOrders([]);
    setPaymentAttempt(null);
    setAssetsByOrder({});
    setAssetErrorsByOrder({});
    setSellerAssets({});
    setSellerListings([]);
    setPaymentAttemptsByOrder({});
    setExpandedPaymentOrderId(null);
    setRefundsByOrder({});
    setRefundErrorsByOrder({});
    setRefundLoading({});
    setRefundReasons({});
    refundRequestsInFlightRef.current.clear();
    refundSubmissionsInFlightRef.current.clear();
    refundLoadedRef.current.clear();
    refundIdempotencyRef.current = {};
    setRefundBusyOrderId(null);
    setNotice({ kind: "success", message: "You have been signed out." });
    setView("marketplace");
  }

  return (
    <div className="shell" data-theme={theme}>
      <a className="skip-link" href="#main-content">Skip to content</a>
      <nav className="nav" aria-label="Main navigation">
        <a className="brand" href="/" onClick={(event) => { event.preventDefault(); setView("marketplace"); setSelectedListing(null); }} aria-label="TREVYQO home">
          <span className="brand-mark">T</span><span>TREVYQO</span>
        </a>
        <div className="nav-actions">
          <button className={view === "marketplace" ? "nav-link active" : "nav-link"} aria-current={view === "marketplace" ? "page" : undefined} onClick={() => { setView("marketplace"); setSelectedListing(null); }}>Marketplace</button>
          {user && <button className={view === "orders" ? "nav-link active" : "nav-link"} aria-current={view === "orders" ? "page" : undefined} onClick={() => { setOrdersLoading(true); setView("orders"); }}>Orders</button>}
          {user && <button className={view === "library" ? "nav-link active" : "nav-link"} aria-current={view === "library" ? "page" : undefined} onClick={() => openLibrary()}>My library</button>}
          {user && <button className={view === "seller" ? "nav-link active" : "nav-link"} aria-current={view === "seller" ? "page" : undefined} onClick={() => { setSellerListingsLoading(true); setView("seller"); }}>Seller studio</button>}
          {user && <button className={view === "organizations" ? "nav-link active" : "nav-link"} aria-current={view === "organizations" ? "page" : undefined} onClick={() => setView("organizations")}>Organizations</button>}
          {user ? <button className="nav-auth" onClick={signOut}>Sign out</button> : <button className="nav-auth" onClick={() => setView("auth")}>Sign in</button>}
          <button
            className="theme-toggle"
            type="button"
            onClick={() => setTheme((current) => current === "dark" ? "light" : "dark")}
            aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            aria-pressed={theme === "light"}
            title={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
          >
            <span aria-hidden="true">{theme === "dark" ? "☼" : "◐"}</span>
          </button>
        </div>
      </nav>

      {notice && <div className={`global-notice ${notice.kind}`} role={notice.kind === "error" ? "alert" : "status"} aria-live={notice.kind === "error" ? "assertive" : "polite"}><span>{notice.message}</span><button type="button" onClick={() => setNotice(null)} aria-label="Dismiss message">×</button></div>}

      <main id="main-content" tabIndex={-1}>

      {view === "marketplace" && !selectedListing && (
        <>
          <section className="hero">
            <p className="eyebrow">A PRODUCT-FIRST TECHNOLOGY ECOSYSTEM</p>
            <h1>Make digital work <span>matter.</span></h1>
            <p className="hero-copy">Discover useful digital products and professional services from independent creators. Clear offers. Real value. Secure, verified delivery.</p>
            <form className="search-form" onSubmit={submitSearch} role="search">
              <label className="sr-only" htmlFor="marketplace-search">Search marketplace</label>
              <input id="marketplace-search" type="search" value={searchInput} onChange={(event) => setSearchInput(event.target.value)} placeholder="Search products, templates, services..." />
              <button type="submit">Search</button>
            </form>
            <div className="status-line" role="status" aria-live="polite"><span className="status-dot" aria-hidden="true" /> Live marketplace catalog</div>
          </section>
          <section className="catalog" aria-labelledby="catalog-title" aria-busy={loading}>
            <div className="section-heading"><div><p className="eyebrow">CURATED DISCOVERY</p><h2 id="catalog-title">Explore the marketplace</h2></div><span className="result-count" aria-live="polite">{totalCount.toLocaleString()} {totalCount === 1 ? "result" : "results"}</span></div>
            <div className="catalog-controls">
              <div className="category-list" aria-label="Filter by category">
              <button className={selectedCategory === null ? "category-chip active" : "category-chip"} aria-pressed={selectedCategory === null} onClick={() => { setLoading(true); setSelectedCategory(null); }} type="button">All categories</button>
              {categories.map((category) => <button className={selectedCategory === category.id ? "category-chip active" : "category-chip"} aria-pressed={selectedCategory === category.id} key={category.id} onClick={() => { setLoading(true); setSelectedCategory(category.id); }} type="button">{category.name}</button>)}
              </div>
              <label className="sort-control">Sort by
                <select value={ordering} onChange={(event) => { setLoading(true); setOrdering(event.target.value as ListingOrdering); }}>
                  <option value="-created_at">Newest first</option>
                  <option value="created_at">Oldest first</option>
                  <option value="price_minor_units">Price: low to high</option>
                  <option value="-price_minor_units">Price: high to low</option>
                </select>
              </label>
            </div>
            {error && <div className="notice" role="alert"><strong>Marketplace connection unavailable.</strong><span>{error}</span><button onClick={() => void loadCatalog(page)}>Retry</button></div>}
            {loading ? <div className="empty-state" aria-live="polite">Loading marketplace…</div> : !error && listings.length === 0 ? <div className="empty-state"><strong>No published offers yet.</strong><span>New products and services will appear here after seller and listing review.</span></div> : (
              <>
                <div className="listing-grid">
                  {listings.map((listing) => <ListingCard key={listing.id} listing={listing} onOpen={() => { setSelectedListing(listing); setNotice(null); }} />)}
                </div>
                {hasMore && <div className="load-more"><button type="button" onClick={() => void loadCatalog(page + 1, true)} disabled={loading}>{loading ? "Loading…" : "Load more"}</button></div>}
              </>
            )}
          </section>
        </>
      )}

      {view === "marketplace" && selectedListing && (
        <section className="detail-page">
          <button className="back-link" onClick={() => setSelectedListing(null)}>← Back to marketplace</button>
          <div className="detail-layout">
            <div className="detail-main">
              <div className="detail-art"><span>{selectedListing.kind === "digital_product" ? "DIGITAL PRODUCT" : "PROFESSIONAL SERVICE"}</span><span className="detail-symbol">◇</span></div>
              <p className="eyebrow">{selectedListing.category_name} · BY {selectedListing.seller_name}</p>
              <h1 className="detail-title">{selectedListing.title}</h1>
              <p className="detail-summary">{selectedListing.summary}</p>
              <div className="detail-description">{selectedListing.description}</div>
              <div className="trust-list"><span>✓ Seller-reviewed marketplace listing</span><span>✓ Payment verified server-side</span>{selectedListing.kind === "digital_product" && <span>✓ Private file delivery after confirmed payment</span>}</div>
            </div>
            <aside className="purchase-panel">
              <span className="eyebrow">ONE-TIME PURCHASE</span>
              <strong className="purchase-price">{formatPrice(selectedListing.price_minor_units, selectedListing.currency)}</strong>
              <p>{selectedListing.kind === "digital_product" ? "Digital delivery becomes available in your library only after verified payment and a successful security scan." : "The seller will coordinate service milestones after the order is confirmed."}</p>
              <button className="primary-button" onClick={() => void buyListing(selectedListing)} disabled={busy || Boolean(checkoutIssue(selectedListing))}>{busy ? "Preparing secure checkout…" : checkoutIssue(selectedListing) ?? (user ? "Continue to secure checkout" : "Sign in to purchase")}</button>
              <small>Payment is confirmed by the provider webhook, never by the browser redirect.</small>
            </aside>
          </div>
        </section>
      )}

      {view === "auth" && (
        <section className="auth-page">
          <div className="auth-card">
            <p className="eyebrow">YOUR TREVYQO ACCOUNT</p><h1 className="panel-title">{authMode === "login" ? "Welcome back." : "Create your account."}</h1>
            <p className="panel-copy">Access your orders, purchases, and seller workspace.</p>
            <form className="stack-form" onSubmit={(event) => void handleAuth(event)}>
              {authMode === "register" && <label>Display name<input name="display_name" required minLength={2} maxLength={80} autoComplete="name" /></label>}
              <label>Email address<input name="email" type="email" required autoComplete="email" /></label>
              <label>Password<input name="password" type="password" required minLength={12} maxLength={128} autoComplete={authMode === "login" ? "current-password" : "new-password"} /></label>
              <button className="primary-button" disabled={busy}>{busy ? "Please wait…" : authMode === "login" ? "Sign in" : "Create account"}</button>
            </form>
            <button className="text-button" onClick={() => setAuthMode(authMode === "login" ? "register" : "login")}>{authMode === "login" ? "New to TREVYQO? Create an account" : "Already registered? Sign in"}</button>
            <p className="fine-print">Passwords must meet the server's password policy. Seller publishing requires separate administrator approval.</p>
          </div>
        </section>
      )}

      {view === "orders" && (
        <section className="workspace-page" aria-busy={ordersLoading}>
          <div className="section-heading"><div><p className="eyebrow">PURCHASE HISTORY</p><h2>Your orders</h2></div><button className="secondary-button" onClick={() => void refreshOrders()}>Refresh status</button></div>
          <p className="panel-copy">An order is marked paid only after the provider's verified webhook is processed. A checkout redirect alone is not proof of payment.</p>
          {providerReturnStatus && <div className="payment-state"><strong>Payment provider returned: {providerReturnStatus.replaceAll("_", " ")}</strong><span>This is an untrusted browser navigation result, not a payment confirmation. The order below shows the verified server-side state.</span></div>}
          {paymentAttempt && <div className="payment-state"><strong>Latest payment attempt: {paymentAttempt.status.replaceAll("_", " ")}</strong><span>{paymentAttempt.failure_code ? `Reference: ${paymentAttempt.failure_code}` : "Check this page again after the provider confirms your payment."}</span></div>}
          {ordersLoading ? <div className="empty-state" role="status" aria-live="polite">Loading your orders…</div> : orders.length === 0 ? <div className="empty-state">No orders found for this account.</div> : <div className="order-list">{orders.map((order) => <article className="order-card" key={order.id}>
            <div className="order-top"><div><span className="eyebrow">ORDER {order.id.slice(0, 8).toUpperCase()}</span><h3>{order.item_title}</h3><span className="muted">Seller: {order.seller_name}</span></div><span className={`status-pill ${order.status}`}>{order.status.replaceAll("_", " ")}</span></div>
            <div className="order-bottom"><strong>{formatPrice(order.total_minor_units, order.currency)}</strong><span>{new Date(order.created_at).toLocaleString()}</span></div>
            {order.status === "awaiting_payment" && <button className="text-button" onClick={() => setNotice({ kind: "info", message: "If a payment attempt is pending or unresolved, do not start another payment. Contact support for reconciliation." })}>Payment help</button>}
            {(order.status === "paid" || order.status === "fulfilled") && <div className="refund-panel">
              {refundLoading[order.id] ? <span className="muted" role="status">Checking refund status…</span>
                : refundErrorsByOrder[order.id] ? <div className="notice" role="alert"><strong>Refund status unavailable</strong><span>{refundErrorsByOrder[order.id]} Refresh orders to retry.</span></div>
                : refundsByOrder[order.id] ? <div className="payment-state">
                  <strong>Refund request: {refundsByOrder[order.id]?.status.replaceAll("_", " ")}</strong>
                  <span>{refundStatusDescription(refundsByOrder[order.id]!)}</span>
                  {refundsByOrder[order.id]?.provider_refund_executed && <span>Provider refund execution confirmed.</span>}
                </div>
                : <form className="seller-form" onSubmit={(event) => void submitRefundRequest(event, order.id)}>
                  <h3>Request a refund</h3>
                  <label htmlFor={"refund-reason-" + order.id}>Reason for refund</label>
                  <textarea id={"refund-reason-" + order.id} value={refundReasons[order.id] ?? ""} maxLength={500} rows={3} required
                    onChange={(event) => setRefundReasons((current) => ({ ...current, [order.id]: event.target.value }))} />
                  <button className="secondary-button" type="submit" disabled={refundBusyOrderId === order.id || !(refundReasons[order.id] ?? "").trim()}>
                    {refundBusyOrderId === order.id ? "Submitting…" : "Submit refund request"}
                  </button>
                  <small>Requests are subject to server-side payment and ledger validation and staff review. No payment is reversed by this action.</small>
                </form>}
            </div>}

            <button className="text-button" type="button" aria-expanded={expandedPaymentOrderId === order.id} onClick={() => void togglePaymentAttempts(order.id)}>
              {expandedPaymentOrderId === order.id ? "Hide payment attempts" : "View payment attempts"}
            </button>
            {expandedPaymentOrderId === order.id && <div className="payment-attempt-list" aria-live="polite">
              {paymentAttemptsLoading[order.id] ? <span className="muted">Loading payment history…</span>
                : (paymentAttemptsByOrder[order.id] ?? []).length === 0 ? <span className="muted">No payment attempts recorded for this order.</span>
                  : (paymentAttemptsByOrder[order.id] ?? []).map((attempt) => <div className="payment-attempt-row" key={attempt.id}>
                    <div><strong>{attempt.provider} · {attempt.status.replaceAll("_", " ")}</strong><span className="muted">Updated {new Date(attempt.updated_at).toLocaleString()}</span></div>
                    <span className="muted">{formatPrice(attempt.amount_minor_units, attempt.currency)}{attempt.expires_at ? ` · Expires ${new Date(attempt.expires_at).toLocaleString()}` : ""}</span>
                    {attempt.failure_code && <span className="muted">Reference: {attempt.failure_code}</span>}
                  </div>)}
            </div>}
            {(order.status === "paid" || order.status === "fulfilled") && order.item_kind === "digital_product" && <button className="text-button" onClick={() => void openLibrary()}>Open purchased files →</button>}
          </article>)}</div>}
        </section>
      )}

      {view === "library" && (
        <section className="workspace-page" aria-busy={ordersLoading}>
          <div className="section-heading"><div><p className="eyebrow">SECURE DIGITAL DELIVERY</p><h2>My library</h2></div><button className="secondary-button" onClick={() => { setAssetsByOrder({}); setAssetErrorsByOrder({}); void refreshOrders(); }}>Refresh files</button></div>
          <p className="panel-copy">Only paid or fulfilled purchases appear here. Files remain private and download access is checked by the server on every request.</p>
          {ordersLoading ? <div className="empty-state" role="status" aria-live="polite">Loading your library…</div> : orders.filter((order) => (order.status === "paid" || order.status === "fulfilled") && order.item_kind === "digital_product").length === 0 ? <div className="empty-state">Your purchased digital products will appear here after verified payment.</div> : <div className="library-list">{orders.filter((order) => (order.status === "paid" || order.status === "fulfilled") && order.item_kind === "digital_product").map((order) => <article className="library-card" key={order.id}>
            <div><span className="eyebrow">PURCHASED PRODUCT</span><h3>{order.item_title}</h3><span className="muted">Order {order.id.slice(0, 8)} · {formatPrice(order.total_minor_units, order.currency)}</span></div>
            <div className="asset-list">{assetErrorsByOrder[order.id] ? <div className="notice" role="alert"><strong>Unable to load files</strong><span>{assetErrorsByOrder[order.id]} Use Refresh files to retry.</span></div> : assetsByOrder[order.id] === undefined ? <span className="muted" role="status">Loading available files…</span> : (assetsByOrder[order.id] ?? []).length === 0 ? <span className="muted">No files are available for this purchase yet. Check again after seller upload and security scanning.</span> : (assetsByOrder[order.id] ?? []).map((asset) => <div className="asset-row" key={asset.id}><span>{asset.original_filename}<small>{(asset.size_bytes / 1024 / 1024).toFixed(2)} MB · SHA-256 verified</small></span><button className="secondary-button" disabled={asset.scan_status !== "ready"} onClick={() => void downloadAsset(order.id, asset.id, asset.original_filename).catch((reason: unknown) => setNotice({ kind: "error", message: messageOf(reason) }))}>Download</button></div>)}</div>
          </article>)}</div>}
        </section>
      )}

      {view === "organizations" && user && <OrganizationWorkspace />}

      {view === "seller" && (
        <SellerStudio
          user={user}
          categories={categories}
          listings={sellerListings}
          listingsLoading={sellerListingsLoading}
          assets={sellerAssets}
          setAssets={setSellerAssets}
          onRefresh={async () => {
            setSellerListingsLoading(true);
            try {
              const [profile, result] = await Promise.all([getMe(), getSellerListings()]);
              setUser(profile); setSellerListings(result.results);
            } finally {
              setSellerListingsLoading(false);
            }
          }}
          onNotice={setNotice}
        />
      )}

      </main>
      <footer><span>© {new Date().getFullYear()} TREVYQO TECHNOLOGY</span><span>Built around real utility.</span></footer>
    </div>
  );
}

function SellerStudio({
  user, categories, listings, listingsLoading, assets, setAssets, onRefresh, onNotice,
}: {
  user: UserProfile | null;
  categories: Category[];
  listings: Listing[];
  listingsLoading: boolean;
  assets: Record<number, DigitalAsset[]>;
  setAssets: Dispatch<SetStateAction<Record<number, DigitalAsset[]>>>;
  onRefresh: () => Promise<void>;
  onNotice: (notice: Notice | null) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [profileBusy, setProfileBusy] = useState(false);
  const [sellerOrders, setSellerOrders] = useState<Order[]>([]);
  const [ordersBusy, setOrdersBusy] = useState(true);
  const [ledgerSummary, setLedgerSummary] = useState<SellerLedgerSummary | null>(null);
  const [ledgerLoading, setLedgerLoading] = useState(true);
  const [assetErrors, setAssetErrors] = useState<Record<number, string>>({});
  const [assetLoading, setAssetLoading] = useState<Record<number, boolean>>({});
  const [editingListing, setEditingListing] = useState<Listing | null>(null);

  const refreshLedger = useCallback(async () => {
    try {
      const summary = await getSellerLedgerSummary();
      setLedgerSummary(summary);
    } catch (reason) {
      onNotice({ kind: "error", message: messageOf(reason) });
    } finally {
      setLedgerLoading(false);
    }
  }, [onNotice]);

  useEffect(() => {
    let active = true;
    getSellerLedgerSummary()
      .then((summary) => {
        if (active) setLedgerSummary(summary);
      })
      .catch((reason: unknown) => {
        if (active) onNotice({ kind: "error", message: messageOf(reason) });
      })
      .finally(() => {
        if (active) setLedgerLoading(false);
      });
    return () => { active = false; };
  }, [onNotice]);

  const refreshSellerOrders = useCallback(async () => {
    setOrdersBusy(true);
    try {
      const result = await getSellerOrders();
      setSellerOrders(result.results);
    } catch (reason) {
      onNotice({ kind: "error", message: messageOf(reason) });
    } finally {
      setOrdersBusy(false);
    }
  }, [onNotice]);

  useEffect(() => {
    let active = true;
    getSellerOrders()
      .then((result) => { if (active) setSellerOrders(result.results); })
      .catch((reason: unknown) => {
        if (active) onNotice({ kind: "error", message: messageOf(reason) });
      })
      .finally(() => { if (active) setOrdersBusy(false); });
    return () => { active = false; };
  }, [onNotice]);

  useEffect(() => {
    let active = true;
    listings.filter((listing) => listing.kind === "digital_product")
      .forEach((listing) => {
        if (!assets[listing.id]) {
          setAssetLoading((current) => ({ ...current, [listing.id]: true }));
          void getListingAssets(listing.id)
            .then((result) => {
              if (active) {
                setAssets((current) => ({ ...current, [listing.id]: result }));
                setAssetErrors((current) => { const next = { ...current }; delete next[listing.id]; return next; });
              }
            })
            .catch((reason: unknown) => {
              if (active) setAssetErrors((current) => ({ ...current, [listing.id]: messageOf(reason) }));
            })
            .finally(() => {
              if (active) setAssetLoading((current) => ({ ...current, [listing.id]: false }));
            });
        }
      });
    return () => { active = false; };
  }, [listings, assets, setAssets]);

  async function createOffer(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    setBusy(true);
    try {
      const input = {
        title: String(form.get("title") ?? "").trim(),
        summary: String(form.get("summary") ?? "").trim(),
        description: String(form.get("description") ?? "").trim(),
        kind: String(form.get("kind")) as Listing["kind"],
        price_minor_units: Number(form.get("price_minor_units")),
        currency: String(form.get("currency") ?? "AFN").toUpperCase(),
        category: Number(form.get("category")),
      };
      const listing = editingListing
        ? await updateListing(editingListing.id, input)
        : await createListing(input);
      formElement.reset();
      setEditingListing(null);
      onNotice({
        kind: "success",
        message: editingListing
          ? `Draft updated: ${listing.title}.`
          : `Draft created: ${listing.title}. Attach files for digital products, then submit for review.`,
      });
      await onRefresh();
    } catch (reason) { onNotice({ kind: "error", message: messageOf(reason) }); }
    finally { setBusy(false); }
  }

  async function uploadFile(listingId: number, file?: File) {
    if (!file) return;
    setBusy(true);
    try {
      const asset = await uploadListingAsset(listingId, file);
      setAssets((current) => ({ ...current, [listingId]: [...(current[listingId] ?? []), asset] }));
      setAssetErrors((current) => { const next = { ...current }; delete next[listingId]; return next; });
      onNotice({ kind: "success", message: "File uploaded to private quarantine. It is not downloadable until the malware scan succeeds." });
    } catch (reason) { onNotice({ kind: "error", message: messageOf(reason) }); }
    finally { setBusy(false); }
  }

  async function refreshAssets(listingId: number) {
    setBusy(true);
    setAssetLoading((current) => ({ ...current, [listingId]: true }));
    try {
      const currentAssets = await getListingAssets(listingId);
      setAssets((current) => ({ ...current, [listingId]: currentAssets }));
      setAssetErrors((current) => { const next = { ...current }; delete next[listingId]; return next; });
      onNotice({ kind: "info", message: "File scan statuses have been refreshed from the server." });
    } catch (reason) {
      setAssetErrors((current) => ({ ...current, [listingId]: messageOf(reason) }));
      onNotice({ kind: "error", message: `Unable to refresh private assets: ${messageOf(reason)}` });
    } finally {
      setAssetLoading((current) => ({ ...current, [listingId]: false }));
      setBusy(false);
    }
  }

  async function removeFile(listingId: number, assetId: string) {
    setBusy(true);
    try {
      await removeListingAsset(listingId, assetId);
      setAssets((current) => ({
        ...current,
        [listingId]: (current[listingId] ?? []).filter((asset) => asset.id !== assetId),
      }));
      onNotice({ kind: "success", message: "The private asset was removed from this draft." });
    } catch (reason) {
      onNotice({ kind: "error", message: messageOf(reason) });
    } finally {
      setBusy(false);
    }
  }

  async function handleSubmit(listingId: number) {
    setBusy(true);
    try {
      await submitListing(listingId);
      onNotice({ kind: "success", message: "Listing submitted for administrator review." });
      await onRefresh();
    } catch (reason) { onNotice({ kind: "error", message: messageOf(reason) }); }
    finally { setBusy(false); }
  }

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setProfileBusy(true);
    try {
      await updateSellerProfile({
        display_name: String(form.get("display_name") ?? "").trim(),
        bio: String(form.get("bio") ?? "").trim(),
        website_url: String(form.get("website_url") ?? "").trim(),
      });
      onNotice({ kind: "success", message: "Seller profile updated." });
      await onRefresh();
    } catch (reason) { onNotice({ kind: "error", message: messageOf(reason) }); }
    finally { setProfileBusy(false); }
  }

  return (
    <section className="workspace-page" aria-busy={listingsLoading || ordersBusy}>
      <div className="section-heading"><div><p className="eyebrow">SELLER WORKSPACE</p><h2>Seller studio</h2></div><span className={user?.seller_profile.is_approved ? "status-pill paid" : "status-pill awaiting_payment"}>{user?.seller_profile.is_approved ? "Seller approved" : "Approval pending"}</span></div>
      <p className="panel-copy">Manage your offers and digital assets. New listings are drafts and are never public until approved and published by marketplace moderation.</p>
      {!user?.seller_profile.is_approved && <div className="notice"><strong>Seller approval required</strong><span>You can prepare your profile and drafts. Uploading digital assets and submitting offers require administrator approval.</span></div>}
      <div className="seller-grid">
        <form className="seller-form" key={`${user?.id ?? "guest"}-${user?.seller_profile.display_name ?? ""}-${user?.seller_profile.bio ?? ""}-${user?.seller_profile.website_url ?? ""}`} onSubmit={(event) => void saveProfile(event)}>
          <h3>Seller profile</h3>
          <label>Display name<input name="display_name" required maxLength={80} defaultValue={user?.seller_profile.display_name ?? ""} /></label>
          <label>Short bio<textarea name="bio" maxLength={500} rows={3} defaultValue={user?.seller_profile.bio ?? ""} /></label>
          <label>Website URL<input name="website_url" type="url" maxLength={200} defaultValue={user?.seller_profile.website_url ?? ""} placeholder="https://example.com" /></label>
          <button className="secondary-button" disabled={profileBusy}>{profileBusy ? "Saving…" : "Save profile"}</button>
        </form>
        <form className="seller-form" key={editingListing?.id ?? "new-listing"} onSubmit={(event) => void createOffer(event)}>
          <h3>{editingListing ? "Edit draft" : "Create a product or service"}</h3>
          <label>Title<input name="title" required maxLength={120} defaultValue={editingListing?.title ?? ""} /></label>
          <label>Short summary<input name="summary" required maxLength={240} defaultValue={editingListing?.summary ?? ""} /></label>
          <label>Description<textarea name="description" required maxLength={10000} rows={4} defaultValue={editingListing?.description ?? ""} /></label>
          <div className="form-row"><label>Offer type<select name="kind" defaultValue={editingListing?.kind ?? "digital_product"}><option value="digital_product">Digital product</option><option value="professional_service">Professional service</option></select></label><label>Currency<select name="currency" defaultValue={editingListing?.currency ?? "AFN"}><option value="AFN">AFN</option></select></label></div>
          <label>Price in minor units<input name="price_minor_units" type="number" min="1" max="99999999" step="1" required placeholder="e.g. 15000 = 150 AFN" defaultValue={editingListing?.price_minor_units ?? ""} /></label>
          <label>Category<select name="category" required defaultValue={editingListing ? String(editingListing.category) : ""}><option value="" disabled>Select a category</option>{categories.map((category) => <option value={category.id} key={category.id}>{category.name}</option>)}</select></label>
          <button className="primary-button" disabled={busy}>{busy ? "Saving…" : editingListing ? "Save changes" : "Save draft"}</button>
          {editingListing && <button className="text-button" type="button" onClick={() => setEditingListing(null)}>Cancel editing</button>}
          <small>Use integer minor units. The server validates category, seller ownership, and listing status.</small>
        </form>
      </div>
      <div className="seller-offers" aria-busy={ledgerLoading}>
        <div className="section-heading">
          <h3>Financial overview</h3>
          <button className="secondary-button" type="button" onClick={() => { setLedgerLoading(true); void refreshLedger(); }} disabled={ledgerLoading}>
            {ledgerLoading ? "Refreshing…" : "Refresh ledger"}
          </button>
        </div>
        {ledgerLoading ? <div className="empty-state" role="status">Loading verified ledger…</div>
          : !ledgerSummary ? <div className="empty-state">Financial ledger is unavailable for this seller account.</div>
            : <>
              <div className="seller-grid">
                <div className="seller-form"><small>Payable balance</small><h3>{formatPrice(ledgerSummary.payable_balance_minor_units, ledgerSummary.currency)}</h3></div>
                <div className="seller-form"><small>Total credited</small><h3>{formatPrice(ledgerSummary.total_credited_minor_units, ledgerSummary.currency)}</h3></div>
                <div className="seller-form"><small>Total debited</small><h3>{formatPrice(ledgerSummary.total_debited_minor_units, ledgerSummary.currency)}</h3></div>
              </div>
              <p className="muted">{ledgerSummary.payouts_enabled ? "Payouts are enabled by the backend." : "Payouts are not enabled. This is an accounting summary, not a withdrawable amount."}</p>
              {ledgerSummary.entries.length === 0 ? <div className="empty-state">No ledger entries recorded yet.</div>
                : <div className="order-list">{ledgerSummary.entries.map((entry) => <article className="order-card" key={entry.id}>
                  <div className="order-top"><div><strong>Order {entry.order_id.slice(0, 8).toUpperCase()}</strong><span className="muted">{new Date(entry.created_at).toLocaleString()}</span></div><span className="status-pill">{entry.side}</span></div>
                  <strong>{formatPrice(entry.amount_minor_units, entry.currency)}</strong>
                </article>)}</div>}
            </>}
      </div>
      <div className="seller-offers">
        <div className="section-heading"><h3>Orders received</h3><button className="secondary-button" onClick={() => void refreshSellerOrders()} disabled={ordersBusy}>{ordersBusy ? "Refreshing…" : "Refresh orders"}</button></div>
        {ordersBusy ? <div className="empty-state" role="status" aria-live="polite">Loading customer orders…</div> : sellerOrders.length === 0 ? <div className="empty-state">No customer orders received yet.</div> : sellerOrders.map((order) => <article className="seller-offer" key={order.id}>
          <div className="seller-offer-head"><div><strong>{order.item_title}</strong><span className="muted">Order {order.id.slice(0, 8)} · {new Date(order.created_at).toLocaleString()}</span></div><span className="status-pill">{order.status.replaceAll("_", " ")}</span></div>
          <div className="order-bottom"><strong>{formatPrice(order.total_minor_units, order.currency)}</strong><span>{order.item_kind.replaceAll("_", " ")}</span></div>
        </article>)}
      </div>
      <div className="seller-offers"><h3>Your offers</h3>{listingsLoading ? <div className="empty-state" role="status" aria-live="polite">Loading your offers…</div> : listings.length === 0 ? <div className="empty-state">No seller offers found.</div> : listings.map((listing) => <article className="seller-offer" key={listing.id}>
        <div className="seller-offer-head"><div><strong>{listing.title}</strong><span className="muted">{formatPrice(listing.price_minor_units, listing.currency)} · {listing.kind.replaceAll("_", " ")}</span></div><span className="status-pill">{listing.status.replaceAll("_", " ")}</span></div>
        {listing.kind === "digital_product" && (listing.status === "draft" || listing.status === "rejected") && <div className="asset-upload"><label>Upload product file<input type="file" disabled={busy || !user?.seller_profile.is_approved} onChange={(event) => void uploadFile(listing.id, event.currentTarget.files?.[0])} /></label><span className="muted">Private storage · up to 50 MiB · malware scan required</span></div>}
        {listing.kind === "digital_product" && <div className="asset-management">
          <button className="text-button" type="button" disabled={busy} onClick={() => void refreshAssets(listing.id)}>Refresh scan status</button>
          {(assets[listing.id] ?? []).map((asset) => <div className="asset-status-row" key={asset.id}>
            <span className="asset-status">{asset.original_filename}<small>{asset.scan_status.replaceAll("_", " ")}</small></span>
            {(listing.status === "draft" || listing.status === "rejected") && <button className="text-button" type="button" disabled={busy} onClick={() => void removeFile(listing.id, asset.id)}>Remove</button>}
          </div>)}
          {assetLoading[listing.id] && <span className="muted" role="status" aria-live="polite">Loading private assets…</span>}
          {assetErrors[listing.id] && <div className="notice" role="alert"><strong>Private assets could not be loaded</strong><span>{assetErrors[listing.id]}</span></div>}
          {!assetLoading[listing.id] && !assetErrors[listing.id] && (assets[listing.id] ?? []).length === 0 && <span className="muted">No active private assets attached.</span>}
        </div>}
        {(listing.status === "draft" || listing.status === "rejected") && <div className="seller-offer-actions">
          <button className="secondary-button" disabled={busy} onClick={() => setEditingListing(listing)}>Edit draft</button>
          <button className="secondary-button" disabled={busy || !user?.seller_profile.is_approved} onClick={() => void handleSubmit(listing.id)}>Submit for review</button>
        </div>}
      </article>)}</div>
    </section>
  );
}
