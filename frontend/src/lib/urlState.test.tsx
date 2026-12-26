import { act, render, screen } from "@testing-library/react";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { useEffect } from "react";
import { describe, expect, it } from "vitest";

import { dateOrEmpty, pageFrom, useUrlState } from "./urlState";

type Api = ReturnType<typeof useUrlState<{ status: string; date_from: string; page: string }>>;
const handle: { current: Api | null } = { current: null };

function Probe() {
  const state = useUrlState({ status: "", date_from: "", page: "1" }, (v) => ({
    ...v,
    date_from: dateOrEmpty(v.date_from),
  }));
  useEffect(() => {
    handle.current = state;
  });
  return <p data-testid="values">{JSON.stringify(state.values)}</p>;
}

function renderAt(path: string) {
  const router = createMemoryRouter([{ path: "/list", element: <Probe /> }], {
    initialEntries: [path],
  });
  render(<RouterProvider router={router} />);
  return router;
}

describe("useUrlState (filters kept in the address)", () => {
  it("reads values from the address, with defaults and sanitising", () => {
    renderAt("/list?status=failed&date_from=not-a-date&page=3");
    expect(JSON.parse(screen.getByTestId("values").textContent ?? "")).toEqual({
      status: "failed",
      date_from: "",
      page: "3",
    });
  });

  it("writes only non-default values and replaces the history entry", async () => {
    const router = renderAt("/list");
    const before = router.state.historyAction;
    await act(async () => handle.current?.update({ status: "available", page: "2" }));
    expect(router.state.location.search).toBe("?status=available&page=2");
    expect(router.state.historyAction).toBe("REPLACE");
    expect(before).not.toBe("PUSH");
    await act(async () => handle.current?.update({ page: "1", status: "" }));
    expect(router.state.location.search).toBe("");
  });

  it("page and date helpers", () => {
    expect(pageFrom("4")).toBe(4);
    expect(pageFrom("0")).toBe(1);
    expect(pageFrom("x")).toBe(1);
    expect(dateOrEmpty("2026-12-18")).toBe("2026-12-18");
    expect(dateOrEmpty("18/12/2026")).toBe("");
  });
});
