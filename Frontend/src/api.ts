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

export interface Page<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000/api/v1"
).replace(/\/$/, "");

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: { Accept: "application/json" },
    signal,
  });

  if (!response.ok) {
    throw new Error(`Marketplace API returned ${response.status}.`);
  }

  return (await response.json()) as T;
}

export function getCategories(signal?: AbortSignal) {
  return getJson<Page<Category>>("/categories/", signal);
}

export function getListings(
  search: string,
  categoryId: number | null,
  page: number,
  signal?: AbortSignal,
) {
  const params = new URLSearchParams();
  if (search.trim()) params.set("search", search.trim());
  if (categoryId !== null) params.set("category", String(categoryId));
  if (page > 1) params.set("page", String(page));
  const query = params.size ? `?${params.toString()}` : "";
  return getJson<Page<Listing>>(`/listings/${query}`, signal);
}

export function formatPrice(minorUnits: number, currency: string) {
  try {
    const formatter = new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
    });
    const fractionDigits = formatter.resolvedOptions().maximumFractionDigits ?? 2;
    return formatter.format(minorUnits / 10 ** fractionDigits);
  } catch {
    return `${minorUnits} ${currency} (minor units)`;
  }
}
