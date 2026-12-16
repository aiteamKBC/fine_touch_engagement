/**
 * Browser audio devices for the agent workspace (provider-neutral).
 *
 * Everything here stays inside the browser: the microphone is opened only for the agent's own
 * device check (level meter), and no audio is recorded, stored or sent anywhere. Sending call
 * audio is the job of the provider media session (./session.ts), which is connected only when a
 * telephony provider is integrated.
 *
 * Every resource opened here (microphone tracks, audio contexts, test tones) is released by the
 * functions that return it, so leaving the check or the page frees the device.
 */
import type { ReportableDeviceStatus } from "../calls/api";

export interface MediaSupport {
  /** getUserMedia needs a secure context (HTTPS, or localhost during development). */
  secureContext: boolean;
  microphone: boolean;
  deviceList: boolean;
  /** Choosing the speaker (HTMLMediaElement.setSinkId) is not available in every browser. */
  outputSelection: boolean;
  audioProcessing: boolean;
}

type SinkElement = HTMLAudioElement & { setSinkId?: (id: string) => Promise<void> };

function audioContextClass(): typeof AudioContext | undefined {
  if (typeof window === "undefined") return undefined;
  const w = window as Window & { webkitAudioContext?: typeof AudioContext };
  return window.AudioContext ?? w.webkitAudioContext;
}

export function detectSupport(): MediaSupport {
  const devices = typeof navigator !== "undefined" ? navigator.mediaDevices : undefined;
  return {
    secureContext: typeof window !== "undefined" && window.isSecureContext === true,
    microphone: typeof devices?.getUserMedia === "function",
    deviceList: typeof devices?.enumerateDevices === "function",
    outputSelection:
      typeof HTMLMediaElement !== "undefined" && "setSinkId" in HTMLMediaElement.prototype,
    audioProcessing: audioContextClass() !== undefined,
  };
}

/** The status to report when the browser cannot run a device check at all, or null. */
export function unsupportedReason(support: MediaSupport): ReportableDeviceStatus | null {
  if (!support.secureContext || !support.microphone) return "unsupported";
  return null;
}

/** Map a getUserMedia failure to the status reported to the server. */
export function classifyMicrophoneError(error: unknown): ReportableDeviceStatus {
  const name = error instanceof DOMException || error instanceof Error ? error.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") return "no_permission";
  if (name === "NotFoundError" || name === "OverconstrainedError") return "no_microphone";
  return "error";
}

export async function openMicrophone(deviceId?: string): Promise<MediaStream> {
  const audio: MediaTrackConstraints = {
    echoCancellation: true,
    noiseSuppression: true,
    autoGainControl: true,
    ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
  };
  return navigator.mediaDevices.getUserMedia({ audio, video: false });
}

export function releaseStream(stream: MediaStream | null | undefined): void {
  stream?.getTracks().forEach((track) => track.stop());
}

export interface AudioDevice {
  id: string;
  label: string;
}

/** Labels are only available after microphone permission is granted. */
export async function listAudioDevices(): Promise<{
  inputs: AudioDevice[];
  outputs: AudioDevice[];
}> {
  const all = await navigator.mediaDevices.enumerateDevices();
  const pick = (kind: MediaDeviceKind) =>
    all
      .filter((device) => device.kind === kind && device.deviceId)
      .map((device, index) => ({ id: device.deviceId, label: device.label || `#${index + 1}` }));
  return { inputs: pick("audioinput"), outputs: pick("audiooutput") };
}

/** A hint only: browsers do not report whether a device is a headset. */
export function looksLikeHeadset(label: string): boolean {
  return /head(set|phone)|earbud|earphone|airpods|سماع/i.test(label);
}

/**
 * Microphone level 0..1, reported about ten times a second. Returns a function that stops the
 * meter and closes its audio context (the stream itself is released by its owner).
 */
export function startLevelMeter(stream: MediaStream, onLevel: (level: number) => void): () => void {
  const Context = audioContextClass();
  if (!Context) return () => undefined;
  const context = new Context();
  const source = context.createMediaStreamSource(stream);
  const analyser = context.createAnalyser();
  analyser.fftSize = 1024;
  source.connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  const timer = window.setInterval(() => {
    analyser.getFloatTimeDomainData(samples);
    let sum = 0;
    for (const value of samples) sum += value * value;
    const rms = Math.sqrt(sum / samples.length);
    onLevel(Math.min(1, rms * 4));
  }, 100);
  return () => {
    window.clearInterval(timer);
    source.disconnect();
    void context.close();
  };
}

/**
 * Play a short, quiet test tone on the chosen speaker. Resolves when the tone has finished;
 * rejects if the browser refuses audio output or the device.
 */
export async function playTestTone(outputDeviceId?: string, durationMs = 900): Promise<void> {
  const Context = audioContextClass();
  if (!Context) throw new Error("audio_unavailable");
  const context = new Context();
  const oscillator = context.createOscillator();
  const gain = context.createGain();
  oscillator.frequency.value = 440;
  gain.gain.value = 0.08;
  const destination = context.createMediaStreamDestination();
  oscillator.connect(gain).connect(destination);
  const element = new Audio() as SinkElement;
  element.srcObject = destination.stream;
  try {
    if (outputDeviceId && typeof element.setSinkId === "function") {
      await element.setSinkId(outputDeviceId);
    }
    oscillator.start();
    await element.play();
    await new Promise((resolve) => window.setTimeout(resolve, durationMs));
  } finally {
    oscillator.stop();
    element.pause();
    element.srcObject = null;
    void context.close();
  }
}

/** Short two-tone alert for an incoming call; silently does nothing if audio is blocked. */
export function playRingAlert(): void {
  const Context = audioContextClass();
  if (!Context) return;
  try {
    const context = new Context();
    const gain = context.createGain();
    gain.gain.value = 0.06;
    gain.connect(context.destination);
    [0, 0.25].forEach((offset, index) => {
      const tone = context.createOscillator();
      tone.frequency.value = index === 0 ? 660 : 880;
      tone.connect(gain);
      tone.start(context.currentTime + offset);
      tone.stop(context.currentTime + offset + 0.18);
    });
    window.setTimeout(() => void context.close(), 800);
  } catch {
    // Autoplay rules may block sound until the agent interacts with the page: the visual alert
    // still shows.
  }
}

const STORAGE_KEY = "ftec.audio.devices";

export interface DevicePreference {
  inputId?: string;
  outputId?: string;
  headsetConfirmed?: boolean;
}

/** Per-browser convenience only; never required for correctness. */
export function loadPreference(): DevicePreference {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    const value: unknown = raw ? JSON.parse(raw) : {};
    return typeof value === "object" && value !== null ? (value as DevicePreference) : {};
  } catch {
    return {};
  }
}

export function savePreference(preference: DevicePreference): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(preference));
  } catch {
    // Storage blocked (private window, policy): the check still works for this page.
  }
}
