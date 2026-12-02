import { formatPrice, type Listing } from "../../api";

interface ListingCardProps {
  listing: Listing;
  onOpen: () => void;
}

/** Presentation-only marketplace card; data and navigation remain in App. */
export default function ListingCard({ listing, onOpen }: ListingCardProps) {
  const kindLabel = listing.kind === "digital_product"
    ? "DIGITAL PRODUCT"
    : "PROFESSIONAL SERVICE";

  return (
    <article className="listing-card">
      <button
        className="listing-open"
        type="button"
        onClick={onOpen}
        aria-label={`View ${listing.title}`}
      >
        <div className="listing-art">
          <span>{kindLabel}</span>
          <span className="art-symbol" aria-hidden="true">
            {listing.kind === "digital_product" ? "◇" : "↗"}
          </span>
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
            <span aria-hidden="true">View details ↗</span>
          </div>
        </div>
      </button>
    </article>
  );
}
