import { Link } from "react-router";
import { useTranslation } from "react-i18next";

export function NotFoundPage() {
  const { t } = useTranslation();

  return (
    <div className="space-y-4">
      <h1 className="ui-page-title">{t("notFound.title")}</h1>
      <Link to="/" className="ui-link">
        {t("notFound.back")}
      </Link>
    </div>
  );
}
