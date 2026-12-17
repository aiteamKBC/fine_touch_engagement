/** Channel product catalogue, product details (media, variants, sets) and the master catalogue. */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Box, FileText, Layers, Package } from "lucide-react";
import { useState } from "react";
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
  Filters,
  Item,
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
import { RecordLink } from "../../features/crm/drill";
import { BackLink } from "./CustomersPages";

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
      </span>
    );
  }
  return <Money value={row.price_min} currency={row.price_currency} />;
}

function AvailabilityBadge({ state }: { state: string | null | undefined }) {
  const { t } = useTranslation();
  if (!state) return null;
  const tone = state === "in_stock" ? "green" : state === "out_of_stock" ? "red" : "neutral";
  return <Badge tone={tone}>{t(`crm.availability.${state}`, { defaultValue: state })}</Badge>;
}

export function ProductsPage() {
  const { t } = useTranslation();
  const name = useBilingual();
  const { filters, update, page, setPage, channel } = useListState({
    q: "",
    status: "active",
    product_type: "",
    is_set: "",
    availability: "",
    linked: "",
    sort: "name",
  });
  const query = useQuery({
    queryKey: ["crm", "products", channel, filters, page],
    queryFn: () => fetchProducts({ channel, ...filters, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("crm.nav.products")}
        description={t("crm.products.subtitle")}
        actions={
          <Link to="/crm/catalogue" className="ui-btn-secondary">
            <Layers aria-hidden className="size-4" />
            {t("crm.nav.catalogue")}
          </Link>
        }
      />
      <Card>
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
                (f) => [f.value, `${f.value} (${f.n})`] as [string, string],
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
              className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4"
              data-testid="products-grid"
            >
              {query.data.results.map((row) => (
                <li
                  key={row.product_key}
                  className="flex gap-3 rounded-card border border-line bg-surface p-3 shadow-card"
                >
                  <ProductImage url={row.image_url} alt={name(row.name_ar, row.name_en)} />
                  <div className="min-w-0 flex-1 space-y-1.5">
                    <Link
                      to={`/crm/products/${encodeURIComponent(row.product_key)}`}
                      className="ui-link line-clamp-2 text-sm font-medium"
                    >
                      {name(row.name_ar, row.name_en, t("crm.products.untitled"))}
                    </Link>
                    <p className="text-sm">
                      <PriceRange row={row} />
                    </p>
                    <div className="flex flex-wrap gap-1">
                      <ChannelBadge code={row.channel_code} />
                      {row.is_set && (
                        <Badge tone="amber">
                          {t("crm.products.set", { count: row.piece_count ?? 0 })}
                        </Badge>
                      )}
                      <AvailabilityBadge state={row.availability_state} />
                      {row.status !== "active" && (
                        <Badge>
                          {t(`crm.productStatus.${row.status}`, { defaultValue: row.status })}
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
            const label = t(`crm.media.kind.${item.media_kind}`, { defaultValue: item.media_kind });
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
  const en = i18n.language === "en";
  const pick = (ar?: string | null, english?: string | null) =>
    plainText(en ? english || ar : ar || english) || null;
  const rows: [string, string | null][] = [
    [t("crm.products.materials"), pick(detail?.materials_ar, detail?.materials_en)],
    [t("crm.products.dimensions"), pick(detail?.dimensions_ar, detail?.dimensions_en)],
    [t("crm.products.care"), pick(detail?.care_ar, detail?.care_en)],
    [t("crm.columns.category"), product.product_type || product.category || null],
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
    <dl className="ui-dl">
      {rows
        .filter(([, value]) => value)
        .map(([label, value]) => (
          <Item key={label} label={label}>
            <span className="whitespace-pre-line">{value}</span>
          </Item>
        ))}
      {sizes.map(([label, value]) => (
        <Item key={label} label={label}>
          {t("crm.products.cm", { value })}
        </Item>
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
    <div className="space-y-6">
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
        <div className={page ? "grid gap-6 xl:grid-cols-3" : "grid gap-6"}>
          <div className="space-y-6">
            <Card>
              <MediaGallery media={data.media} title={title} />
            </Card>
          </div>
          <div className={page ? "space-y-6 xl:col-span-2" : "space-y-6"}>
            <Card
              title={
                <span className="flex flex-wrap items-center gap-2">
                  <ChannelBadge code={data.product.channel_code} />
                  {data.product.is_set && (
                    <Badge tone="amber">
                      {t("crm.products.set", { count: data.product.piece_count ?? 0 })}
                    </Badge>
                  )}
                  <AvailabilityBadge state={data.product.availability_state} />
                  <Badge>
                    {t(`crm.productStatus.${data.product.status}`, {
                      defaultValue: data.product.status,
                    })}
                  </Badge>
                </span>
              }
            >
              <dl className="ui-dl mb-5">
                <Item label={t("crm.columns.price")}>
                  <PriceRange row={data.product} />
                </Item>
                {data.product.available_qty !== null && (
                  <Item label={t("crm.products.quantity")}>
                    <Num value={data.product.available_qty} />
                  </Item>
                )}
                {data.sales && (
                  <Item label={t("crm.products.sold")}>
                    {t("crm.products.soldSummary", {
                      units: data.sales.units,
                      orders: data.sales.orders,
                    })}
                  </Item>
                )}
                {data.sales && (
                  <Item label={t("crm.products.salesValue")}>
                    <Money value={data.sales.value} />
                  </Item>
                )}
                {data.quote_requests !== undefined && (
                  <Item label={t("crm.nav.quotes")}>
                    <Num value={data.quote_requests} />
                  </Item>
                )}
              </dl>
              {description && (
                <p className="mb-5 text-sm leading-relaxed whitespace-pre-line text-fg">
                  {description}
                </p>
              )}
              <Specifications detail={data.detail} product={data.product} />
            </Card>

            {data.variants.length > 0 && (
              <Card title={t("crm.products.variants")}>
                <div className="ui-table-wrap">
                  <table className="ui-table">
                    <thead>
                      <tr>
                        <th>{t("crm.products.variant")}</th>
                        <th>{t("crm.products.sku")}</th>
                        <th>{t("crm.columns.price")}</th>
                        <th>{t("crm.columns.availability")}</th>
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
                            <Money value={variant.price} currency={data.product.price_currency} />
                          </td>
                          <td>
                            <AvailabilityBadge state={variant.availability_state} />
                            {variant.available_qty !== null && (
                              <span className="ms-2 text-xs text-fg-muted">
                                <Num value={variant.available_qty} />
                              </span>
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

            <MasterCard data={data} canReview={can(PERM.review)} />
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
              {t(`crm.masterStatus.${data.master.status}`, { defaultValue: data.master.status })}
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
                    <th>{t("crm.catalogue.listings")}</th>
                    <th>{t("crm.columns.price")}</th>
                    <th>{t("crm.catalogue.identity")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.results.map((row) => (
                    <tr key={row.catalogue_key}>
                      <td className="font-medium">
                        {row.is_master ? (
                          name(row.name_ar, row.name_en)
                        ) : (
                          <Link
                            to={`/crm/products/${encodeURIComponent(row.catalogue_key)}`}
                            className="ui-link"
                          >
                            {name(row.name_ar, row.name_en)}
                          </Link>
                        )}
                      </td>
                      <td>{t(`crm.masterKind.${row.kind}`, { defaultValue: row.kind })}</td>
                      <td>
                        <span className="flex flex-wrap gap-1">
                          {(row.channel_codes ?? []).map((code) => (
                            <ChannelBadge key={code} code={code} />
                          ))}
                        </span>
                      </td>
                      <td>
                        <Num value={row.listings} />
                      </td>
                      <td>
                        <PriceRange
                          row={{
                            price_min: row.price_min,
                            price_max: row.price_max,
                            price_on_request: false,
                            price_currency: null,
                          }}
                        />
                      </td>
                      <td>
                        {row.is_master ? (
                          <Badge tone="green">{t("crm.catalogue.master")}</Badge>
                        ) : (
                          <Badge>{t("crm.catalogue.single")}</Badge>
                        )}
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
