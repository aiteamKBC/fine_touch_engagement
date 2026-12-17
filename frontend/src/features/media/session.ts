/**
 * Provider media boundary (T025 §7.1): the one place where call audio will meet the browser.
 *
 * A telephony provider integration supplies an implementation of `ProviderMediaSession`
 * (WebRTC, SIP over WebSocket, or the provider's browser SDK) and registers it with
 * `setProviderMediaSession`. Until then the workspace uses `unconnectedSession`, which states
 * plainly that call audio is not connected: it never pretends to carry audio, and it never
 * opens the microphone or transmits anything.
 *
 * The rest of the workspace (call controls, devices, keypad) talks only to this interface, so
 * connecting a provider does not change the application around it.
 */
export type ProviderMediaState =
  | "not_connected" // no provider media integration in this application yet
  | "connecting"
  | "connected"
  | "reconnecting"
  | "failed";

export interface MediaDevicesChoice {
  inputId?: string;
  outputId?: string;
}

export interface ProviderMediaSession {
  readonly state: ProviderMediaState;
  /** Whether this session can carry a call's audio at all. */
  readonly available: boolean;
  /** Prepare audio for a call the server has connected to this agent. */
  attach(callId: string, devices: MediaDevicesChoice): Promise<void>;
  /** Stop the call's audio and release the microphone and speaker. */
  detach(): void;
  /** Local microphone mute (the server's mute state is the record of truth). */
  setMuted(muted: boolean): void;
  setDevices(devices: MediaDevicesChoice): Promise<void>;
  subscribe(listener: (state: ProviderMediaState) => void): () => void;
}

export const unconnectedSession: ProviderMediaSession = {
  state: "not_connected",
  available: false,
  attach: async () => undefined,
  detach: () => undefined,
  setMuted: () => undefined,
  setDevices: async () => undefined,
  subscribe: () => () => undefined,
};

let current: ProviderMediaSession = unconnectedSession;

export function providerMediaSession(): ProviderMediaSession {
  return current;
}

/** Called once by a provider integration at start-up. */
export function setProviderMediaSession(session: ProviderMediaSession): void {
  current = session;
}
