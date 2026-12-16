import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

/**
 * Tests never open network sockets. This stand-in behaves like a server without live updates:
 * it closes at once with 4503, so pages fall back to automatic refresh (polling), which is what
 * the request mocks in each test exercise. Tests may replace it with vi.stubGlobal.
 */
class UnavailableWebSocket {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;
  readyState = 0;
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;

  constructor(public url: string) {
    setTimeout(() => {
      this.readyState = 3;
      this.onclose?.({ code: 4503, reason: "", wasClean: true } as CloseEvent);
    }, 0);
  }

  send() {}

  close() {
    this.readyState = 3;
  }
}

// Installed directly (not with vi.stubGlobal) so vi.unstubAllGlobals() in a test keeps it.
Object.defineProperty(globalThis, "WebSocket", {
  value: UnavailableWebSocket,
  writable: true,
  configurable: true,
});

afterEach(() => {
  cleanup();
});
