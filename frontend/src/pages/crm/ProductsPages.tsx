/** Channel product catalogue, product details (media, variants, sets) and the master catalogue. */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Box, FileText, Layers, Package } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";

import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  PageHeader,
  Spinner,
  useErrorMessage,
} from "../../components/ui";
import {
  fetchCatalogue,
  fetchProduct,
  fetchProducts,
  linkProductToNewMaster,
  type Media,
  type ProductDetail,
  type ProductRow,
} from "../../features/crm/api";
import {
  ChannelBadge,
  DateText,
  Filters,
  Ltr,
  Money,
  Num,
  Pagination,
  PERM,
  ProductImage,
  SearchBox,
  SelectFilter,
  useBilingual,
  useCan,
  useListState,
} from "../../features/crm/components";
import { plainText } from "../../lib/format";
import { AccessError } from "../../features/crm/access";
import { type DrillTarget, RecordLink, useDrill } from "../../features/crm/drill";
import { BackLink } from "./CustomersPages";
import { unrecognised } from "../../lib/labels";
import { Fact, FACTS_CLASS } from "../../features/orders/components";

const PAGE_SIZE = 24;

function PriceRange({
  row,
}: {
  row: Pick<ProductRow, "price_min" | "price_max" | "price_on_request" | "price_currency">;
}) {
  const { t } = useTranslation();
  if (row.price_on_request && row.price_min === null)
    return <span className="text-fg-muted">{t("crm.products.onRequest")}</span>;
  if (row.price_min === null)
    return <span className="text-fg-muted">{t("crm.products.noPrice")}</span>;
  if (row.price_max !== null && row.price_max !== row.price_min) {
    return (
      <span>
        <Money value={row.price_min} currency={row.price_currency} /> –{" "}
        <Money value={row.price_max} currency={row.price_currency} />
        <CurrencyNotRecorded currency={row.price_currency} />
      </span>
    );
  }
  return (
    <span>
      <Money value={row.price_min} currency={row.price_currency} />
      <CurrencyNotRecorded currency={row.price_currency} />
    </span>
  );
}

/** Shown when the source records a price without its currency (F-07): never assumed. */
function CurrencyNotRecorded({ currency }: { currency: string | null | undefined }) {
  const { t } = useTranslation();
  if (currency) return null;
  return (
    <span className="ms-1 text-xs text-fg-muted" data-testid="currency-not-recorded">
      ({t("crm.products.currencyNotRecorded")})
    </span>
  );
}

function AvailabilityBadge({ state }: { state: string | null | undefined }) {
  const { t } = useTranslation();
  if (!state) return null;
  const tone = state === "in_stock" ? "green" : state === "out_of_stock" ? "red" : "neutral";
  return (
    <Badge tone={tone}>
      {t(`crm.availability.${state}`, { defaultValue: unrecognised(t, state) })}
    </Badge>
  );
}

/** Human-readable product category: a known translation, otherwise the words of the code. */
export function useCategoryLabel() {
  const { t, i18n } = useTranslation();
  return (value: string | null | undefined): string => {
    if (!value) return "";
    const code = value.trim();
    const key = `crm.productCategory.${code.toLowerCase()}`;
    if (i18n.exists(key)) return t(key);
    const words = code.replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
    return words.replace(
      /(^|\s)(\p{Ll})/gu,
      (_, space: string, letter: string) => `${space}${letter.toUpperCase()}`,
    );
  };
}

/** One products destination: channel listings and the master catalogue as two tabs. */
export function ProductTabs({ active }: { active: "listings" | "catalogue" }) {
  const { t } = useTranslation();
  const tabs = [
    { key: "listings", to: "/crm/products", label: t("crm.products.tabs.listings") },
    { key: "catalogue", to: "/crm/catalogue", label: t("crm.products.tabs.catalogue") },
  ] as const;
  return (
    <div className="space-y-2">
      <nav
        aria-label={t("crm.nav.products")}
        className="-mx-1 flex gap-1 overflow-x-auto border-b border-line px-1"
        data-testid="product-tabs"
      >
        {tabs.map((tab) => {
          const selected = tab.key === active;
          return (
            <Link
              key={tab.key}
              to={tab.to}
              aria-current={selected ? "page" : undefined}
              data-testid={`product-tab-${tab.key}`}
              className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-gold ${
                selected
                  ? "border-walnut text-fg"
                  : "border-transparent text-fg-muted hover:text-fg"
              }`}
            >
              {tab.label}
            </Link>
          );
        })}
      </nav>
      <p className="ui-hint">{t("crm.products.tabsHint")}</p>
    </div>
  );
}

export function ProductsPage() {
  const { t } = useTranslation();
  const name = useBilingual();
  const category = useCategoryLabel();
  const { filters, update, page, setPage, channel } = useListState({
    q: "",
    status: "active",
    product_type: "",
    is_set: "",
    availability: "",
    linked: "",
    master: "",
    sort: "name",
  });
  const query = useQuery({
    queryKey: ["crm", "products", channel, filters, page],
    queryFn: () => fetchProducts({ channel, ...filters, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="space-y-6">
      <PageHeader title={t("crm.nav.products")} description={t("crm.products.subtitle")} />
      <ProductTabs active="listings" />
      <Card>
        {filters.master && (
          <div
            className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-card border border-line bg-surface-2/70 px-3 py-2 text-sm"
            data-testid="master-filter"
          >
            <span>{t("crm.products.masterFilterActive")}</span>
            <button
              type="button"
              className="ui-link"
              onClick={() => update({ master: "" })}
              data-testid="master-filter-clear"
            >
              {t("crm.products.masterFilterClear")}
            </button>
          </div>
        )}
        <Filters>
          <SearchBox
            label={t("crm.products.search")}
            value={filters.q}
            onChange={(q) => update({ q })}
          />
          <SelectFilter
            label={t("crm.columns.category")}
            value={filters.product_type}
            onChange={(product_type) => update({ product_type })}
            options={[
              ["", t("common.all")],
              ...(query.data?.facets ?? []).map(
                (f) => [f.value, `${category(f.value)} (${f.n})`] as [string, string],
              ),
            ]}
          />
          <SelectFilter
            label={t("crm.products.kind")}
            value={filters.is_set}
            onChange={(is_set) => update({ is_set })}
            options={[
              ["", t("common.all")],
              ["true", t("crm.products.sets")],
              ["false", t("crm.products.items")],
            ]}
          />
          <SelectFilter
            label={t("crm.columns.availability")}
            value={filters.availability}
            onChange={(availability) => update({ availability })}
            options={[
              ["", t("common.all")],
              ["in_stock", t("crm.availability.in_stock")],
              ["out_of_stock", t("crm.availability.out_of_stock")],
              ["not_tracked", t("crm.availability.not_tracked")],
            ]}
          />
          <SelectFilter
            label={t("crm.columns.status")}
            value={filters.status}
            onChange={(status) => update({ status })}
            options={[
              ["active", t("crm.productStatus.active")],
              ["hidden", t("crm.productStatus.hidden")],
              ["all", t("common.all")],
            ]}
          />
          <SelectFilter
            label={t("crm.products.masterLink")}
            value={filters.linked}
            onChange={(linked) => update({ linked })}
            options={[
              ["", t("common.all")],
              ["true", t("crm.products.linked")],
              ["false", t("crm.products.notLinked")],
            ]}
          />
          <SelectFilter
            label={t("crm.sort.label")}
            value={filters.sort}
            onChange={(sort) => update({ sort })}
            options={[
              ["name", t("crm.sort.name")],
              ["price", t("crm.sort.priceLow")],
              ["-price", t("crm.sort.priceHigh")],
              ["-updated", t("crm.sort.recentlyUpdated")],
            ]}
          />
        </Filters>
        <ErrorAlert error={query.error} />
        {query.isPending && <Spinner />}
        {query.data &&
          (query.data.results.length === 0 ? (
            <EmptyState icon={Package}>{t("crm.empty.products")}</EmptyState>
          ) : (
            <ul
              className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4"
              data-testid="products-grid"
            >
              {query.data.results.map((row) => (
                <li
                  key={row.product_key}
                  className="flex gap-3 rounded-card border border-line bg-surface p-3 shadow-card"
                >
                  <ProductImage url={row.image_url} alt={name(row.name_ar, row.name_en)} />
                  <div className="min-w-0 flex-1 space-y-1.5">
                    <RecordLink
                      to={{ kind: "product", key: row.product_key }}
                      className="ui-link line-clamp-2 text-sm font-medium"
                      testId="product-open"
                    >
                      {name(row.name_ar, row.name_en, t("crm.products.untitled"))}
                    </RecordLink>
                    <p className="text-sm">
                      <PriceRange row={row} />
                    </p>
                    <div className="flex flex-wrap gap-1">
                      <ChannelBadge code={row.channel_code} />
                      {row.is_set && (
                        <Badge tone="amber">
                          {row.piece_count
                            ? t("crm.products.set", { count: row.piece_count })
                            : t("crm.products.setUnknown")}
                        </Badge>
                      )}
                      <AvailabilityBadge state={row.availability_state} />
                      {row.status !== "active" && (
                        <Badge>
                          {t(`crm.productStatus.${row.status}`, {
                            defaultValue: unrecognised(t, row.status),
                          })}
                        </Badge>
                      )}
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          ))}
        {query.data && (
          <Pagination page={page} pageSize={PAGE_SIZE} count={query.data.count} onPage={setPage} />
        )}
      </Card>
    </div>
  );
}

function MediaGallery({ media, title }: { media: Media[]; title: string }) {
  const { t } = useTranslation();
  const images = media.filter((m) => m.media_kind === "image_2d");
  const others = media.filter((m) => m.media_kind !== "image_2d");
  const [selected, setSelected] = useState(0);
  const current = images[selected];
  const unavailable = media.filter((m) => !m.url).length;
  return (
    <div className="space-y-3">
      <ProductImage url={current?.url} alt={current?.alt || title} size="lg" />
      {images.length > 1 && (
        <ul className="flex flex-wrap gap-2">
          {images.slice(0, 24).map((image, index) => (
            <li key={image.media_key}>
              <button
                type="button"
                onClick={() => setSelected(index)}
                aria-pressed={index === selected}
                aria-label={t("crm.media.show", { n: index + 1 })}
                className={`rounded-control ${index === selected ? "ring-2 ring-gold" : ""}`}
              >
                <ProductImage url={image.url} alt="" size="sm" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {others.length > 0 && (
        <ul className="space-y-1.5 text-sm">
          {others.map((item) => {
            const Icon = item.media_kind === "model_3d" ? Box : FileText;
            const label = t(`crm.media.kind.${item.media_kind}`, {
              defaultValue: unrecognised(t, item.media_kind),
            });
            return (
              <li key={item.media_key} className="flex items-center gap-2">
                <Icon aria-hidden className="size-4 text-walnut" />
                {item.url ? (
                  <a href={item.url} target="_blank" rel="noreferrer noopener" className="ui-link">
                    {label}
                  </a>
                ) : (
                  <span className="text-fg-muted">
                    {label} — {t("crm.media.unavailable")}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {unavailable > 0 && (
        <p className="ui-hint">{t("crm.media.someUnavailable", { count: unavailable })}</p>
      )}
    </div>
  );
}

function variantLabel(options: unknown): string {
  if (Array.isArray(options)) {
    return options
      .map((o) =>
        o && typeof o === "object" && "value" in o ? String((o as { value: unknown }).value) : "",
      )
      .filter(Boolean)
      .join(" / ");
  }
  if (options && typeof options === "object" && "finish" in options)
    return String((options as { finish: unknown }).finish);
  return "";
}

function Specifications({
  detail,
  product,
}: {
  detail: ProductDetail["detail"];
  product: ProductDetail["product"];
}) {
  const { t, i18n } = useTranslation();
  const category = useCategoryLabel();
  const en = i18n.language === "en";
  const pick = (ar?: string | null, english?: string | null) =>
    plainText(en ? english || ar : ar || english) || null;
  const rows: [string, string | null][] = [
    [t("crm.products.materials"), pick(detail?.materials_ar, detail?.materials_en)],
    [t("crm.products.dimensions"), pick(detail?.dimensions_ar, detail?.dimensions_en)],
    [t("crm.products.care"), pick(detail?.care_ar, detail?.care_en)],
    [t("crm.columns.category"), category(product.product_type || product.category) || null],
    [t("crm.products.collection"), product.collection || null],
    [t("crm.products.code"), product.product_code || null],
  ];
  const sizes = [
    [t("crm.products.length"), detail?.length_cm],
    [t("crm.products.width"), detail?.width_cm],
    [t("crm.products.height"), detail?.height_cm],
    [t("crm.products.diameter"), detail?.diameter_cm],
  ].filter(([, v]) => v !== null && v !== undefined) as [string, number][];
  return (
    <dl className={FACTS_CLASS}>
      {rows
        .filter(([, value]) => value)
        .map(([label, value]) => (
          <Fact key={label} label={label}>
            <span className="whitespace-pre-line">{value}</span>
          </Fact>
        ))}
      {sizes.map(([label, value]) => (
        <Fact key={label} label={label}>
          {t("crm.products.cm", { value })}
        </Fact>
      ))}
    </dl>
  );
}

export function ProductDetailPage() {
  const { productKey = "" } = useParams();
  return <ProductDetailView productKey={productKey} />;
}

/** Product details: the product page and the dashboard drawer (layout "drawer": one column). */
export function ProductDetailView({
  productKey,
  layout = "page",
}: {
  productKey: string;
  layout?: "page" | "drawer";
}) {
  const { t } = useTranslation();
  const page = layout === "page";
  const name = useBilingual();
  const can = useCan();
  const { i18n } = useTranslation();
  const query = useQuery({
    queryKey: ["crm", "product", productKey],
    queryFn: () => fetchProduct(productKey),
  });
  const data = query.data;
  const title = data
    ? name(data.product.name_ar, data.product.name_en, t("crm.products.untitled"))
    : t("crm.products.details");
  const description =
    data &&
    plainText(
      i18n.language === "en"
        ? data.detail?.description_en || data.detail?.description_ar
        : data.detail?.description_ar || data.detail?.description_en,
    );
  return (
    <div className="space-y-5">
      {page ? (
        <PageHeader
          title={title}
          actions={<BackLink to="/crm/products" label={t("crm.nav.products")} />}
        />
      ) : (
        <h3 className="text-base font-semibold text-fg">{title}</h3>
      )}
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {data && (
        <div className={page ? "grid items-start gap-5 xl:grid-cols-3" : "grid gap-5"}>
          <div className="min-w-0 space-y-5">
            <Card>
              <MediaGallery media={data.media} title={title} />
            </Card>
            {page && <MasterCard data={data} canReview={can(PERM.review)} />}
          </div>
          <div className={page ? "min-w-0 space-y-5 xl:col-span-2" : "space-y-5"}>
            <Card
              title={
                <span className="flex flex-wrap items-center gap-2">
                  <ChannelBadge code={data.product.channel_code} />
                  {data.product.is_set && (
                    <Badge tone="amber">
                      {data.product.piece_count
                        ? t("crm.products.set", { count: data.product.piece_count })
                        : t("crm.products.setUnknown")}
                    </Badge>
                  )}
                  <AvailabilityBadge state={data.product.availability_state} />
                  <Badge>
                    {t(`crm.productStatus.${data.product.status}`, {
                      defaultValue: unrecognised(t, data.product.status),
                    })}
                  </Badge>
                </span>
              }
            >
              <dl className={`${FACTS_CLASS} mb-4`}>
                <Fact label={t("crm.columns.price")}>
                  <PriceRange row={data.product} />
                </Fact>
                {data.product.available_qty !== null && (
                  <Fact label={t("crm.products.quantity")}>
                    <Num value={data.product.available_qty} />
                  </Fact>
                )}
              </dl>
              {description && (
                <p className="mb-4 border-t border-line pt-3 text-sm leading-relaxed whitespace-pre-line text-fg">
                  {description}
                </p>
              )}
              <div className="border-t border-line pt-3">
                <Specifications detail={data.detail} product={data.product} />
              </div>
            </Card>

            <ProductActivity data={data} />

            {data.variants.length > 0 && (
              <Card title={t("crm.products.variants")}>
                <div className="ui-table-wrap">
                  <table className="ui-table">
                    <thead>
                      <tr>
                        <th>{t("crm.products.variant")}</th>
                        <th>{t("crm.products.sku")}</th>
                        <th>{t("crm.columns.availability")}</th>
                        <th className="text-end">{t("crm.columns.price")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.variants.map((variant) => (
                        <tr key={variant.variant_key}>
                          <td>
                            <span className="flex items-center gap-2">
                              {variant.swatch_hex && (
                                <span
                                  aria-hidden
                                  className="size-4 rounded-full border border-line"
                                  style={{ backgroundColor: variant.swatch_hex }}
                                />
                              )}
                              {name(
                                variant.name_ar,
                                variant.name_en,
                                variantLabel(variant.options) || "—",
                              )}
                            </span>
                          </td>
                          <td>{variant.sku ? <Ltr>{variant.sku}</Ltr> : "—"}</td>
                          <td>
                            <AvailabilityBadge state={variant.availability_state} />
                            {variant.available_qty !== null && (
                              <span className="ms-2 text-xs text-fg-muted">
                                <Num value={variant.available_qty} />
                              </span>
                            )}
                          </td>
                          <td className="text-end whitespace-nowrap">
                            <Money value={variant.price} currency={data.product.price_currency} />
                            {variant.price !== null && (
                              <CurrencyNotRecorded currency={data.product.price_currency} />
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            )}

            {data.components.length > 0 && (
              <Card title={t("crm.products.components", { count: data.components.length })}>
                <ul className="grid gap-3 sm:grid-cols-2" data-testid="set-components">
                  {data.components.map((part) => (
                    <li
                      key={`${part.product_key}-${part.variant_key ?? ""}`}
                      className="flex items-center gap-3"
                    >
                      <ProductImage
                        url={part.image_url}
                        alt={name(part.name_ar, part.name_en)}
                        size="sm"
                      />
                      <div className="min-w-0 text-sm">
                        <RecordLink to={{ kind: "product", key: part.product_key }}>
                          {name(part.name_ar, part.name_en)}
                        </RecordLink>
                        <p className="text-fg-muted">× {part.quantity ?? 1}</p>
                      </div>
                    </li>
                  ))}
                </ul>
              </Card>
            )}

            {data.part_of_sets.length > 0 && (
              <Card title={t("crm.products.partOfSets")}>
                <ul className="space-y-2 text-sm">
                  {data.part_of_sets.map((set) => (
                    <li key={set.product_key}>
                      <RecordLink to={{ kind: "product", key: set.product_key }}>
                        {name(set.name_ar, set.name_en)}
                      </RecordLink>
                    </li>
                  ))}
                </ul>
              </Card>
            )}

            {!page && <MasterCard data={data} canReview={can(PERM.review)} />}
          </div>
        </div>
      )}
    </div>
  );
}

function MasterCard({ data, canReview }: { data: ProductDetail; canReview: boolean }) {
  const { t } = useTranslation();
  const name = useBilingual();
  const queryClient = useQueryClient();
  const message = useErrorMessage();
  const link = useMutation({
    mutationFn: () =>
      linkProductToNewMaster(data.product.product_key, {
        kind: data.product.is_set ? "set" : "item",
        name_ar: data.product.name_ar ?? "",
        name_en: data.product.name_en ?? "",
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["crm"] }),
  });
  return (
    <Card title={t("crm.products.masterProduct")}>
      {data.master ? (
        <div className="space-y-3 text-sm">
          <p className="font-medium text-fg">
            {name(data.master.name_ar, data.master.name_en)}{" "}
            <Badge tone={data.master.status === "active" ? "green" : "amber"}>
              {t(`crm.masterStatus.${data.master.status}`, {
                defaultValue: unrecognised(t, data.master.status),
              })}
            </Badge>
          </p>
          <ul className="space-y-2">
            {data.master.listings.map((listing) => (
              <li key={listing.product_key} className="flex flex-wrap items-center gap-2">
                {listing.channel_code && <ChannelBadge code={listing.channel_code} />}
                <RecordLink to={{ kind: "product", key: listing.product_key }}>
                  {name(listing.name_ar, listing.name_en)}
                </RecordLink>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <div className="space-y-3 text-sm">
          <p className="text-fg-muted">{t("crm.products.noMaster")}</p>
          {data.suggestions.length > 0 && (
            <p>
              {t("crm.products.hasSuggestion")}{" "}
              {canReview && (
                <Link to="/crm/review/products" className="ui-link">
                  {t("crm.review.products")}
                </Link>
              )}
            </p>
          )}
          {canReview && data.suggestions.length === 0 && (
            <Button variant="secondary" onClick={() => link.mutate()} disabled={link.isPending}>
              {t("crm.products.createMaster")}
            </Button>
          )}
          {link.isError && <Alert>{message(link.error)}</Alert>}
        </div>
      )}
    </Card>
  );
}

/** The channel listings linked to one master product (exact filter, B044). */
function masterListingsPath(catalogueKey: string): string {
  const params = new URLSearchParams({
    master: catalogueKey.replace(/^master:/, ""),
    status: "all",
  });
  return `/crm/products?${params.toString()}`;
}

export function CataloguePage() {
  const { t } = useTranslation();
  const name = useBilingual();
  const { filters, update, page, setPage, channel } = useListState({ q: "" });
  const query = useQuery({
    queryKey: ["crm", "catalogue", channel, filters, page],
    queryFn: () => fetchCatalogue({ channel, ...filters, page, page_size: 25 }),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="space-y-6">
      <PageHeader title={t("crm.nav.catalogue")} description={t("crm.catalogue.subtitle")} />
      <ProductTabs active="catalogue" />
      <Card>
        <Filters>
          <SearchBox
            label={t("crm.products.search")}
            value={filters.q}
            onChange={(q) => update({ q })}
          />
        </Filters>
        <ErrorAlert error={query.error} />
        {query.isPending && <Spinner />}
        {query.data &&
          (query.data.results.length === 0 ? (
            <EmptyState icon={Layers}>{t("crm.empty.products")}</EmptyState>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="catalogue-table">
                <thead>
                  <tr>
                    <th>{t("crm.columns.product")}</th>
                    <th>{t("crm.products.kind")}</th>
                    <th>{t("crm.columns.channels")}</th>
                    <th>{t("crm.catalogue.identity")}</th>
                    <th className="text-end">{t("crm.catalogue.listings")}</th>
                    <th className="text-end">{t("crm.columns.price")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.results.map((row) => (
                    <tr key={row.catalogue_key}>
                      <td className="font-medium">
                        {row.is_master ? (
                          <Link
                            to={masterListingsPath(row.catalogue_key)}
                            className="ui-link"
                            data-testid="catalogue-master-link"
                          >
                            {name(row.name_ar, row.name_en)}
                          </Link>
                        ) : (
                          <RecordLink to={{ kind: "product", key: row.catalogue_key }}>
                            {name(row.name_ar, row.name_en)}
                          </RecordLink>
                        )}
                      </td>
                      <td>
                        {t(`crm.masterKind.${row.kind}`, {
                          defaultValue: unrecognised(t, row.kind),
                        })}
                      </td>
                      <td>
                        <span className="flex flex-wrap gap-1">
                          {(row.channel_codes ?? []).map((code) => (
                            <ChannelBadge key={code} code={code} />
                          ))}
                        </span>
                      </td>
                      <td>
                        {row.is_master ? (
                          <Badge tone="green">{t("crm.catalogue.master")}</Badge>
                        ) : (
                          <Badge>{t("crm.catalogue.single")}</Badge>
                        )}
                      </td>
                      <td className="text-end tabular-nums">
                        <Num value={row.listings} />
                      </td>
                      <td className="text-end whitespace-nowrap">
                        <PriceRange
                          row={{
                            price_min: row.price_min,
                            price_max: row.price_max,
                            price_on_request: false,
                            price_currency: null,
                          }}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        {query.data && (
          <Pagination page={page} pageSize={25} count={query.data.count} onPage={setPage} />
        )}
      </Card>
    </div>
  );
}

/** One Product 360 figure; opens the records it counts when there are any (and access allows). */
function ProductFigure({
  label,
  value,
  open,
  testId,
}: {
  label: string;
  value: ReactNode;
  open?: DrillTarget;
  testId: string;
}) {
  const { t } = useTranslation();
  const drill = useDrill();
  const body = (
    <>
      <span className="block text-xs font-medium text-fg-muted">{label}</span>
      <span className="mt-1 block text-lg font-semibold text-fg tabular-nums">{value}</span>
    </>
  );
  const box = "rounded-card border border-line bg-surface-2/40 px-3 py-2.5 text-start";
  if (!open || !drill) {
    return (
      <div className={box} data-testid={testId}>
        {body}
      </div>
    );
  }
  return (
    <button
      type="button"
      className={`${box} hover:border-gold focus-visible:outline-2 focus-visible:outline-gold`}
      aria-label={t("crm.drill.viewRecordsFor", { name: label })}
      data-testid={testId}
      onClick={() => drill.push(open)}
    >
      {body}
    </button>
  );
}

/**
 * Product 360 sales and customers: figures from the product's own order lines on confirmed
 * sales (test records excluded), each opening the records it counts. Historical ledger sales
 * carry no product lines, so they never appear here; buyers are distinct identified customers,
 * purchasers who are not linked to a customer are counted apart.
 */
function ProductActivity({ data }: { data: ProductDetail }) {
  const { t } = useTranslation();
  const can = useCan();
  const name = useBilingual();
  const sales = data.sales;
  const product = data.product.product_key;
  const title = name(data.product.name_ar, data.product.name_en, t("crm.products.untitled"));
  const scoped = (label: string) => `${label} · ${title}`;
  const canQuotes = can(PERM.quotes);
  if (!sales && !canQuotes) return null;
  const opens = (count: number, target: DrillTarget) => (count > 0 ? target : undefined);
  return (
    <Card title={t("crm.product360.title")}>
      <div data-testid="product-360">
        {sales ? (
          <>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              <ProductFigure
                testId="product-buyers"
                label={t("crm.product360.buyers")}
                value={<Num value={sales.buyers} />}
                open={
                  can(PERM.customers) && can(PERM.reports)
                    ? opens(sales.buyers, {
                        kind: "buyers",
                        title: scoped(t("crm.product360.buyers")),
                        params: { product },
                      })
                    : undefined
                }
              />
              <ProductFigure
                testId="product-orders"
                label={t("crm.product360.completedOrders")}
                value={<Num value={sales.orders} />}
                open={opens(sales.orders, {
                  kind: "productSales",
                  title: scoped(t("crm.product360.completedOrders")),
                  params: { product },
                })}
              />
              <ProductFigure
                testId="product-units"
                label={t("crm.product360.units")}
                value={<Num value={sales.units} />}
                open={opens(sales.orders, {
                  kind: "productSales",
                  title: scoped(t("crm.product360.units")),
                  params: { product },
                })}
              />
              <ProductFigure
                testId="product-value"
                label={t("crm.product360.value")}
                value={
                  sales.mixed_currency ? (
                    "—"
                  ) : (
                    <Money value={sales.value} currency={sales.currency} />
                  )
                }
                open={opens(sales.orders, {
                  kind: "productSales",
                  title: scoped(t("crm.product360.value")),
                  params: { product },
                })}
              />
              <ProductFigure
                testId="product-unidentified"
                label={t("crm.product360.unidentified")}
                value={<Num value={sales.unidentified_orders} />}
                open={opens(sales.unidentified_orders, {
                  kind: "sales",
                  title: scoped(t("crm.product360.unidentified")),
                  params: { product, financial_classes: "confirmed", identified: false },
                })}
              />
              <ProductFigure
                testId="product-all-orders"
                label={t("crm.product360.allOrders")}
                value={<Num value={sales.all_orders} />}
                open={opens(sales.all_orders, {
                  kind: "sales",
                  title: scoped(t("crm.product360.allOrders")),
                  params: { product },
                })}
              />
              {canQuotes && data.quote_requests !== undefined && (
                <ProductFigure
                  testId="product-quotes"
                  label={t("crm.nav.quotes")}
                  value={<Num value={data.quote_requests} />}
                  open={opens(data.quote_requests, {
                    kind: "quotes",
                    title: scoped(t("crm.nav.quotes")),
                    params: { product },
                  })}
                />
              )}
            </div>
            <ul className="mt-4 space-y-1 text-xs text-fg-muted">
              {sales.first_sale_date && (
                <li>
                  {t("crm.product360.firstLast")} <DateText value={sales.first_sale_date} /> –{" "}
                  <DateText value={sales.last_sale_date} />
                </li>
              )}
              {sales.suspected_test_orders > 0 && (
                <li>{t("crm.product360.suspected", { count: sales.suspected_test_orders })}</li>
              )}
              {(sales.lines_without_quantity > 0 || sales.lines_without_value > 0) && (
                <li className="text-walnut">
                  {t("crm.product360.incompleteLines", {
                    count: Math.max(sales.lines_without_quantity, sales.lines_without_value),
                  })}
                </li>
              )}
              {sales.mixed_currency && (
                <li className="text-walnut">{t("crm.product360.mixedCurrency")}</li>
              )}
              <li>{t("crm.product360.scope")}</li>
            </ul>
          </>
        ) : (
          canQuotes &&
          data.quote_requests !== undefined && (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              <ProductFigure
                testId="product-quotes"
                label={t("crm.nav.quotes")}
                value={<Num value={data.quote_requests} />}
                open={opens(data.quote_requests, {
                  kind: "quotes",
                  title: scoped(t("crm.nav.quotes")),
                  params: { product },
                })}
              />
            </div>
          )
        )}
      </div>
    </Card>
  );
}
