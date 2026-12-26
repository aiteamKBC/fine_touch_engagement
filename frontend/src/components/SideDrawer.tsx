/**
 * Reusable side drawer (slide-over panel) built on the installed Radix Dialog primitive.
 *
 * - Opens from the inline-end side (right in English, left in Arabic) over a dimmed overlay; about
 *   half the viewport on desktop, the full screen on small screens.
 * - Closes with the close button, Escape or a click on the overlay. The page behind keeps its route,
 *   filters and scroll position (nothing navigates); focus returns to the element that opened it.
 * - Unsaved changes: content registers them with `useUnsavedChanges(true)`; any attempt to close
 *   then asks for confirmation inside the drawer instead of discarding them.
 * - Focus is kept inside while open; the title and description label the dialog for screen readers.
 * - When the content changes inside an open drawer (`focusKey`: a record opened on top of another
 *   or "back"), focus moves to the title and the body scrolls to the top, so keyboard and
 *   screen-reader users are never left on an element that was just hidden.
 */
import { ArrowLeft, ArrowRight, X } from "lucide-react";
import { Dialog } from "radix-ui";
import {
  createContext,
  type ReactNode,
  type RefObject,
  useCallback,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from "react";
import { useTranslation } from "react-i18next";

import { Button } from "./ui";

interface UnsavedRegistry {
  set: (id: string, dirty: boolean) => void;
}

const UnsavedContext = createContext<UnsavedRegistry | null>(null);

/** Mark the drawer as holding unsaved changes while `dirty` is true (no-op outside a drawer). */
export function useUnsavedChanges(dirty: boolean) {
  const registry = useContext(UnsavedContext);
  const id = useId();
  useEffect(() => {
    if (!registry) return;
    registry.set(id, dirty);
    return () => registry.set(id, false);
  }, [registry, id, dirty]);
}

export interface SideDrawerProps {
  open: boolean;
  /** Called with false once the drawer may close (after confirmation if changes are unsaved). */
  onClose: () => void;
  title: ReactNode;
  description?: ReactNode;
  /** Shows a back button (nested records); guarded like closing when changes are unsaved. */
  onBack?: () => void;
  children: ReactNode;
  footer?: ReactNode;
  testId?: string;
  /** Changes when different content is shown in the open drawer (moves focus to the title). */
  focusKey?: string | number;
  /** Extra header controls (before the close button), e.g. "open in a new tab". */
  headerActions?: ReactNode;
  /** Lets the owner ask the drawer's unsaved-changes guard (browser back, see DrillProvider). */
  controlRef?: RefObject<DrawerControl | null>;
}

export interface DrawerControl {
  /** True while content holds unsaved changes. */
  dirty: () => boolean;
  /** Runs `action` now, or after the user confirms discarding unsaved changes. */
  guard: (action: () => void) => void;
}

export function SideDrawer({
  open,
  onClose,
  title,
  description,
  onBack,
  children,
  footer,
  testId = "side-drawer",
  focusKey,
  headerActions,
  controlRef,
}: SideDrawerProps) {
  const { t, i18n } = useTranslation();
  const titleRef = useRef<HTMLHeadingElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const shownKey = useRef(focusKey);
  useEffect(() => {
    if (!open) {
      shownKey.current = undefined;
      return;
    }
    const previous = shownKey.current;
    shownKey.current = focusKey;
    // The first content gets Radix's initial focus; later content changes move focus here.
    if (previous === undefined || previous === focusKey) return;
    bodyRef.current?.scrollTo?.({ top: 0 });
    titleRef.current?.focus();
  }, [open, focusKey]);
  const [dirtyIds, setDirtyIds] = useState<ReadonlySet<string>>(new Set());
  const [pending, setPending] = useState<(() => void) | null>(null);
  const set = useCallback((id: string, dirty: boolean) => {
    setDirtyIds((current) => {
      if (current.has(id) === dirty) return current;
      const next = new Set(current);
      if (dirty) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);
  const registry = useMemo(() => ({ set }), [set]);
  const dirty = dirtyIds.size > 0;
  /** Runs `action` now, or after confirmation when content holds unsaved changes. */
  const guard = (action: () => void) => {
    if (dirty) setPending(() => action);
    else action();
  };
  const requestClose = () => guard(onClose);
  useEffect(() => {
    if (!controlRef) return;
    controlRef.current = { dirty: () => dirty, guard };
  });
  const rtl = i18n.dir() === "rtl";
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) requestClose();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay
          className="fixed inset-0 z-40 bg-fg/40 backdrop-blur-[1px]"
          data-testid={`${testId}-overlay`}
        />
        <Dialog.Content
          dir={rtl ? "rtl" : "ltr"}
          data-testid={testId}
          className={`fixed inset-y-0 z-50 flex w-full flex-col border-line bg-surface shadow-card outline-none md:w-[min(52rem,55vw)] md:min-w-[32rem] ${
            rtl ? "left-0 md:border-r" : "right-0 md:border-l"
          }`}
        >
          <header className="flex items-start gap-3 border-b border-line px-5 py-4">
            {onBack && (
              <button
                type="button"
                onClick={() => guard(onBack)}
                className="inline-flex size-9 shrink-0 items-center justify-center rounded-control text-fg-muted hover:bg-surface-2 hover:text-fg focus-visible:outline-2 focus-visible:outline-gold"
                aria-label={t("drawer.back")}
                data-testid={`${testId}-back`}
              >
                {rtl ? (
                  <ArrowRight aria-hidden className="size-5" />
                ) : (
                  <ArrowLeft aria-hidden className="size-5" />
                )}
              </button>
            )}
            <div className="min-w-0 flex-1">
              <Dialog.Title
                ref={titleRef}
                tabIndex={-1}
                className="ui-section-title truncate outline-none"
              >
                {title}
              </Dialog.Title>
              {description ? (
                <Dialog.Description className="mt-1 text-sm text-fg-muted">
                  {description}
                </Dialog.Description>
              ) : (
                <Dialog.Description className="sr-only">{title}</Dialog.Description>
              )}
            </div>
            {headerActions}
            <Dialog.Close asChild>
              <button
                type="button"
                className="inline-flex size-9 shrink-0 items-center justify-center rounded-control text-fg-muted hover:bg-surface-2 hover:text-fg focus-visible:outline-2 focus-visible:outline-gold"
                aria-label={t("drawer.close")}
                data-testid={`${testId}-close`}
              >
                <X aria-hidden className="size-5" />
              </button>
            </Dialog.Close>
          </header>
          {pending && (
            <div
              role="alertdialog"
              aria-labelledby={`${testId}-confirm-title`}
              className="flex flex-wrap items-center justify-between gap-3 border-b border-gold/60 bg-gold-soft/30 px-5 py-3 text-sm text-walnut"
              data-testid={`${testId}-confirm`}
            >
              <p id={`${testId}-confirm-title`} className="font-medium">
                {t("drawer.unsavedChanges")}
              </p>
              <div className="flex gap-2">
                <Button variant="secondary" onClick={() => setPending(null)} autoFocus>
                  {t("drawer.keepEditing")}
                </Button>
                <Button
                  variant="danger"
                  onClick={() => {
                    const action = pending;
                    setPending(null);
                    setDirtyIds(new Set());
                    action();
                  }}
                >
                  {t("drawer.discard")}
                </Button>
              </div>
            </div>
          )}
          <UnsavedContext.Provider value={registry}>
            <div
              ref={bodyRef}
              className="min-h-0 flex-1 overflow-y-auto px-5 py-5"
              data-testid={`${testId}-body`}
            >
              {children}
            </div>
          </UnsavedContext.Provider>
          {footer && <footer className="border-t border-line px-5 py-3">{footer}</footer>}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
