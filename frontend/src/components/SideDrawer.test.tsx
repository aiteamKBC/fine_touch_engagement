/**
 * Reusable side drawer: the ways it closes, the unsaved-changes guard, the back button and the
 * reading direction.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import i18n from "../i18n";
import { SideDrawer, useUnsavedChanges } from "./SideDrawer";

function Editor() {
  const [value, setValue] = useState("");
  useUnsavedChanges(value !== "");
  return (
    <input aria-label="Note" value={value} onChange={(event) => setValue(event.target.value)} />
  );
}

function Harness({ onBack }: { onBack?: () => void }) {
  const [open, setOpen] = useState(true);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Open
      </button>
      <p data-testid="page-state">page kept</p>
      <SideDrawer open={open} onClose={() => setOpen(false)} title="Records" onBack={onBack}>
        <Editor />
      </SideDrawer>
    </>
  );
}

beforeEach(async () => {
  await i18n.changeLanguage("en");
});

describe("side drawer", () => {
  it("closes with the close button and keeps the page behind it", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    expect(screen.getByRole("dialog", { name: "Records" })).toBeInTheDocument();
    await user.click(screen.getByTestId("side-drawer-close"));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByTestId("page-state")).toHaveTextContent("page kept");
  });

  it("closes with Escape", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("closes on a click outside the panel", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByTestId("side-drawer-overlay"));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("asks before discarding unsaved changes", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.type(screen.getByRole("textbox", { name: "Note" }), "draft");

    await user.keyboard("{Escape}");
    const confirm = await screen.findByTestId("side-drawer-confirm");
    expect(confirm).toHaveTextContent("unsaved changes");
    await user.click(screen.getByRole("button", { name: "Keep editing" }));
    expect(screen.queryByTestId("side-drawer-confirm")).not.toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Note" })).toHaveValue("draft");

    await user.click(screen.getByTestId("side-drawer-close"));
    await screen.findByTestId("side-drawer-confirm");
    await user.click(screen.getByRole("button", { name: "Close without saving" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("guards the back button the same way", async () => {
    const user = userEvent.setup();
    const onBack = vi.fn();
    render(<Harness onBack={onBack} />);
    await user.click(screen.getByTestId("side-drawer-back"));
    expect(onBack).toHaveBeenCalledTimes(1);

    await user.type(screen.getByRole("textbox", { name: "Note" }), "x");
    await user.click(screen.getByTestId("side-drawer-back"));
    expect(onBack).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: "Close without saving" }));
    expect(onBack).toHaveBeenCalledTimes(2);
  });

  it("opens from the left in Arabic and from the right in English", async () => {
    const { unmount } = render(<Harness />);
    expect(screen.getByTestId("side-drawer")).toHaveAttribute("dir", "ltr");
    expect(screen.getByTestId("side-drawer").className).toContain("right-0");
    unmount();

    await i18n.changeLanguage("ar");
    render(<Harness />);
    const panel = screen.getByTestId("side-drawer");
    expect(panel).toHaveAttribute("dir", "rtl");
    expect(panel.className).toContain("left-0");
    expect(screen.getByTestId("side-drawer-close")).toHaveAccessibleName("إغلاق");
  });
});

function Stacked() {
  const [layer, setLayer] = useState(1);
  return (
    <SideDrawer
      open
      onClose={() => undefined}
      title={`Record ${layer}`}
      focusKey={layer}
      onBack={layer > 1 ? () => setLayer(layer - 1) : undefined}
    >
      <button type="button" onClick={() => setLayer(layer + 1)}>
        Open related record
      </button>
    </SideDrawer>
  );
}

describe("side drawer focus", () => {
  it("moves focus to the title when another record opens inside it", async () => {
    const user = userEvent.setup();
    render(<Stacked />);
    await user.click(screen.getByRole("button", { name: "Open related record" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Record 2" })).toHaveFocus());
    await user.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Record 1" })).toHaveFocus());
  });
});
