import { Languages } from "lucide-react";
import { ToggleGroup } from "radix-ui";
import { useTranslation } from "react-i18next";

import { type AppLanguage, isAppLanguage, SUPPORTED_LANGUAGES } from "../i18n";

/**
 * Arabic/English switch (B009). Each language is labelled in its own script.
 * `onChange` lets signed-in layouts persist the preference to the account.
 */
export function LanguageSwitcher({ onChange }: { onChange?: (language: AppLanguage) => void }) {
  const { t, i18n } = useTranslation();

  return (
    <div className="flex items-center gap-2">
      <Languages aria-hidden className="size-4 text-gold" />
      <ToggleGroup.Root
        type="single"
        value={i18n.language}
        onValueChange={(value) => {
          if (isAppLanguage(value)) {
            void i18n.changeLanguage(value);
            onChange?.(value);
          }
        }}
        aria-label={t("language.label")}
        className="inline-flex rounded-control border border-line bg-surface-2/70 p-0.5"
      >
        {SUPPORTED_LANGUAGES.map((lang) => (
          <ToggleGroup.Item
            key={lang}
            value={lang}
            lang={lang}
            className="min-h-8 rounded-[0.375rem] px-3 text-sm text-fg-muted transition-colors hover:text-fg data-[state=on]:bg-surface data-[state=on]:font-medium data-[state=on]:text-walnut data-[state=on]:shadow-control"
          >
            {t(`language.${lang}`)}
          </ToggleGroup.Item>
        ))}
      </ToggleGroup.Root>
    </div>
  );
}
