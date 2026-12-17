/**
 * Pre-shift audio check: microphone permission, microphone and speaker choice, an input level
 * meter, a speaker test and headset confirmation. The result is reported to the server (device
 * readiness on the agent's presence); the audio itself never leaves the browser.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Headphones, Mic, Volume2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Badge, Button, Card, ErrorAlert } from "../../components/ui";
import {
  type DeviceStatus,
  type ReportableDeviceStatus,
  setDeviceStatus,
  WORKSPACE_QUERY_KEY,
} from "../calls/api";
import { ButtonSpinner } from "../calls/components";
import {
  type AudioDevice,
  classifyMicrophoneError,
  detectSupport,
  listAudioDevices,
  loadPreference,
  looksLikeHeadset,
  openMicrophone,
  playTestTone,
  releaseStream,
  savePreference,
  startLevelMeter,
  unsupportedReason,
} from "./devices";

type Phase = "idle" | "checking" | "open" | "failed";

const STATUS_TONE: Record<DeviceStatus, "green" | "amber" | "red" | "neutral"> = {
  unknown: "neutral",
  ready: "green",
  no_permission: "red",
  no_microphone: "red",
  unsupported: "amber",
  error: "red",
};

export function DeviceStatusBadge({ status }: { status: DeviceStatus }) {
  const { t } = useTranslation();
  return <Badge tone={STATUS_TONE[status]}>{t(`audio.status.${status}`)}</Badge>;
}

export function AudioSetup({ serverStatus }: { serverStatus: DeviceStatus }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const support = detectSupport();
  const blocked = unsupportedReason(support);
  const [phase, setPhase] = useState<Phase>("idle");
  const [inputs, setInputs] = useState<AudioDevice[]>([]);
  const [outputs, setOutputs] = useState<AudioDevice[]>([]);
  const [preference, setPreference] = useState(loadPreference);
  const [level, setLevel] = useState(0);
  const [failure, setFailure] = useState<ReportableDeviceStatus | null>(null);
  const [lostDevice, setLostDevice] = useState(false);
  const [toneState, setToneState] = useState<"idle" | "playing" | "failed">("idle");
  const stream = useRef<MediaStream | null>(null);
  const stopMeter = useRef<() => void>(() => undefined);

  const report = useMutation({
    mutationFn: setDeviceStatus,
    onSettled: () => queryClient.invalidateQueries({ queryKey: WORKSPACE_QUERY_KEY }),
  });
  const reportStatus = report.mutate;

  const release = useCallback(() => {
    stopMeter.current();
    stopMeter.current = () => undefined;
    releaseStream(stream.current);
    stream.current = null;
    setLevel(0);
  }, []);

  // Leaving the workspace releases the microphone.
  useEffect(() => release, [release]);

  const remember = (patch: Partial<typeof preference>) => {
    const next = { ...preference, ...patch };
    setPreference(next);
    savePreference(next);
  };

  const open = async (inputId?: string) => {
    release();
    setPhase("checking");
    setFailure(null);
    setLostDevice(false);
    if (blocked) {
      setFailure(blocked);
      setPhase("failed");
      reportStatus(blocked);
      return;
    }
    try {
      const media = await openMicrophone(inputId);
      stream.current = media;
      stopMeter.current = startLevelMeter(media, setLevel);
      if (support.deviceList) {
        const found = await listAudioDevices();
        setInputs(found.inputs);
        setOutputs(found.outputs);
      }
      setPhase("open");
      reportStatus("ready");
    } catch (error) {
      const status = classifyMicrophoneError(error);
      setFailure(status);
      setPhase("failed");
      reportStatus(status);
    }
  };

  // A headset unplugged during the shift: tell the agent and the server.
  useEffect(() => {
    if (!support.deviceList) return;
    const devices = navigator.mediaDevices;
    const onChange = async () => {
      try {
        const found = await listAudioDevices();
        setInputs(found.inputs);
        setOutputs(found.outputs);
        const chosen = preference.inputId;
        const missing =
          found.inputs.length === 0 || (chosen && !found.inputs.some((d) => d.id === chosen));
        if (missing && (phase === "open" || serverStatus === "ready")) {
          setLostDevice(true);
          release();
          setPhase("failed");
          setFailure("no_microphone");
          reportStatus("no_microphone");
        }
      } catch {
        // Listing can fail while the device is changing; the next event retries.
      }
    };
    devices.addEventListener("devicechange", onChange);
    return () => devices.removeEventListener("devicechange", onChange);
  }, [support.deviceList, preference.inputId, phase, serverStatus, release, reportStatus]);

  const testSpeaker = async () => {
    setToneState("playing");
    try {
      await playTestTone(preference.outputId);
      setToneState("idle");
    } catch {
      setToneState("failed");
    }
  };

  const inputLabel =
    inputs.find((d) => d.id === preference.inputId)?.label ?? inputs[0]?.label ?? "";
  const headsetHint = inputLabel && looksLikeHeadset(inputLabel);

  return (
    <Card title={t("audio.title")} actions={<DeviceStatusBadge status={serverStatus} />}>
      <div className="space-y-4" data-testid="audio-setup">
        {!support.secureContext && <Alert tone="warning">{t("audio.insecure")}</Alert>}
        {support.secureContext && !support.microphone && (
          <Alert tone="warning">{t("audio.unsupported")}</Alert>
        )}
        {lostDevice && <Alert tone="error">{t("audio.deviceLost")}</Alert>}
        {failure && !lostDevice && <Alert tone="error">{t(`audio.failure.${failure}`)}</Alert>}

        {phase !== "open" ? (
          <>
            <p className="ui-hint">{t("audio.intro")}</p>
            <Button
              variant={serverStatus === "ready" ? "secondary" : "primary"}
              className="w-full"
              disabled={phase === "checking" || Boolean(blocked)}
              aria-busy={phase === "checking"}
              onClick={() => void open(preference.inputId)}
            >
              {phase === "checking" ? <ButtonSpinner /> : <Mic aria-hidden className="size-4" />}
              {serverStatus === "ready" ? t("audio.recheck") : t("audio.check")}
            </Button>
          </>
        ) : (
          <>
            <label className="block space-y-1.5">
              <span className="ui-label">{t("audio.microphone")}</span>
              <select
                className="ui-select w-full"
                value={preference.inputId ?? ""}
                onChange={(event) => {
                  remember({ inputId: event.target.value || undefined });
                  void open(event.target.value || undefined);
                }}
              >
                <option value="">{t("audio.systemDefault")}</option>
                {inputs.map((device) => (
                  <option key={device.id} value={device.id}>
                    {device.label}
                  </option>
                ))}
              </select>
            </label>
            <div>
              <p className="ui-label mb-1.5">{t("audio.level")}</p>
              <div
                role="meter"
                aria-label={t("audio.level")}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={Math.round(level * 100)}
                className="h-2.5 w-full overflow-hidden rounded-full bg-surface-2"
              >
                <div
                  className="h-full rounded-full bg-walnut transition-[width] duration-100"
                  style={{ width: `${Math.round(level * 100)}%` }}
                />
              </div>
              <p className="ui-hint mt-1">{t("audio.levelHint")}</p>
            </div>
            {support.outputSelection ? (
              <label className="block space-y-1.5">
                <span className="ui-label">{t("audio.speaker")}</span>
                <select
                  className="ui-select w-full"
                  value={preference.outputId ?? ""}
                  onChange={(event) => remember({ outputId: event.target.value || undefined })}
                >
                  <option value="">{t("audio.systemDefault")}</option>
                  {outputs.map((device) => (
                    <option key={device.id} value={device.id}>
                      {device.label}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <p className="ui-hint">{t("audio.noOutputSelection")}</p>
            )}
            <Button
              variant="secondary"
              className="w-full"
              disabled={toneState === "playing"}
              aria-busy={toneState === "playing"}
              onClick={() => void testSpeaker()}
            >
              {toneState === "playing" ? (
                <ButtonSpinner />
              ) : (
                <Volume2 aria-hidden className="size-4" />
              )}
              {t("audio.testSpeaker")}
            </Button>
            {toneState === "failed" && <Alert tone="warning">{t("audio.toneFailed")}</Alert>}
            <label className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={Boolean(preference.headsetConfirmed)}
                onChange={(event) => remember({ headsetConfirmed: event.target.checked })}
              />
              <span>
                <Headphones aria-hidden className="me-1 inline size-4 text-walnut" />
                {t("audio.headsetConfirm")}
                {headsetHint && <span className="ui-hint block">{t("audio.headsetDetected")}</span>}
              </span>
            </label>
            <Button
              variant="secondary"
              className="w-full"
              onClick={() => {
                release();
                setPhase("idle");
              }}
            >
              {t("audio.finish")}
            </Button>
          </>
        )}
        <ErrorAlert error={report.error} />
        <details className="text-sm">
          <summary className="cursor-pointer font-medium text-walnut">
            {t("audio.troubleshooting")}
          </summary>
          <ul className="ui-hint mt-2 list-disc space-y-1 ps-5">
            {(t("audio.tips", { returnObjects: true }) as string[]).map((tip) => (
              <li key={tip}>{tip}</li>
            ))}
          </ul>
        </details>
      </div>
    </Card>
  );
}
