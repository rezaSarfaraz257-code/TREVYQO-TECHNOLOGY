import { useEffect, useMemo, useState, type FormEvent } from "react";

import { formatPrice, getCategories, getListings } from "./api";
import type { Category, Listing } from "./api";

export default function App() {
  const [categories, setCategories] = useState<Category[]>([]);
  const [listings, setListings] = useState<Listing[]>([]);
  const [searchInput, setSearchInput] = useState("");
  const [searchTerm, setSearchTerm] = useState("");
  const [selectedCategory, setSelectedCategory] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    getCategories(controller.signal)
      .then((page) => setCategories(page.results))
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setError(reason instanceof Error ? reason.message : "Unable to load categories.");
        }
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    getListings(searchTerm, controller.signal)
      .then((page) => setListings(page.results))
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setError(reason instanceof Error ? reason.message : "Unable to load marketplace.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [searchTerm]);

  const visibleListings = useMemo(
    () =>
      selectedCategory === null
        ? listings
        : listings.filter((listing) => listing.category === selectedCategory),
    [listings, selectedCategory],
  );

  function submitSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextSearch = searchInput.trim();
    if (nextSearch !== searchTerm) {
      setLoading(true);
      setError(null);
      setSearchTerm(nextSearch);
    }
  }

  function selectCategory(categoryId: number | null) {
    if (categoryId !== selectedCategory) {
      setLoading(true);
      setError(null);
      setSelectedCategory(categoryId);
    }
  }

  return (
    <main className="shell">
      <nav className="nav" aria-label="Main navigation">
        <a className="brand" href="/" aria-label="TREVYQO home">
          <span className="brand-mark">T</span>
          <span>TREVYQO</span>
        </a>
        <span className="nav-note">DIGITAL PRODUCTS / PROFESSIONAL SERVICES</span>
      </nav>

      <section className="hero">
        <p className="eyebrow">A PRODUCT-FIRST TECHNOLOGY ECOSYSTEM</p>
        <h1>Make digital work <span>matter.</span></h1>
        <p className="hero-copy">
          Discover useful digital products and professional services from
          independent creators. Clear offers. Real value. Direct delivery.
        </p>
        <form className="search-form" onSubmit={submitSearch} role="search">
          <label className="sr-only" htmlFor="marketplace-search">Search marketplace</label>
          <input
            id="marketplace-search"
            value={searchInput}
            onChange={(event) => setSearchInput(event.target.value)}
            placeholder="Search products, templates, services..."
          />
          <button type="submit">Search</button>
        </form>
        <div className="status-line">
          <span className="status-dot" />
          Marketplace catalog
        </div>
      </section>

      <section className="catalog" aria-labelledby="catalog-title">
        <div className="section-heading">
          <div>
            <p className="eyebrow">CURATED DISCOVERY</p>
            <h2 id="catalog-title">Explore the marketplace</h2>
          </div>
          <span className="result-count">{visibleListings.length} shown</span>
        </div>

        <div className="category-list" aria-label="Filter by category">
          <button
            className={selectedCategory === null ? "category-chip active" : "category-chip"}
            onClick={() => selectCategory(null)}
            type="button"
          >
            All categories
          </button>
          {categories.map((category) => (
            <button
              className={selectedCategory === category.id ? "category-chip active" : "category-chip"}
              key={category.id}
              onClick={() => selectCategory(category.id)}
              type="button"
            >
              {category.name}
            </button>
          ))}
        </div>

        {error && (
          <div className="notice" role="alert">
            <strong>Marketplace connection unavailable.</strong>
            <span>{error} Start the backend and apply database migrations to load live listings.</span>
          </div>
        )}

        {loading ? (
          <div className="empty-state" aria-live="polite">Loading marketplace…</div>
        ) : !error && visibleListings.length === 0 ? (
          <div className="empty-state">
            <strong>No published offers yet.</strong>
            <span>New products and services will appear here after seller and listing review.</span>
          </div>
        ) : (
          <div className="listing-grid">
            {visibleListings.map((listing) => (
              <article className="listing-card" key={listing.id}>
                <div className="listing-art" aria-hidden="true">
                  <span>{listing.kind === "digital_product" ? "DIGITAL PRODUCT" : "PROFESSIONAL SERVICE"}</span>
                  <span className="art-symbol">{listing.kind === "digital_product" ? "◇" : "↗"}</span>
                </div>
                <div className="listing-content">
                  <div className="listing-meta">
                    <span>{listing.category_name}</span>
                    <span>{listing.seller_name}</span>
                  </div>
                  <h3>{listing.title}</h3>
                  <p>{listing.summary}</p>
                  <div className="listing-bottom">
                    <strong>{formatPrice(listing.price_minor_units, listing.currency)}</strong>
                    <span>Verified listing</span>
                  </div>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <footer>
        <span>© {new Date().getFullYear()} TREVYQO TECHNOLOGY</span>
        <span>Built around real utility.</span>
      </footer>
    </main>
  );
}
