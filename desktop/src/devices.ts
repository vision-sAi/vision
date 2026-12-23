// Which microphone this window listens through and which speakers it plays through (Settings › Voice), for
// dictation, voice mode, read-aloud and the sound check. Kept in this window's own storage: they are this
// computer's devices, not the paired Vision's. Nothing picked is the system's default.
//
// Speakers can be picked only where the web view can send sound somewhere other than the default (setSinkId:
// WebView2, not WebKit); elsewhere the row isn't offered and the system's own setting decides.

const MIC = "mic-device", SPEAKER = "speaker-device";

export const micId = () => localStorage.getItem(MIC) ?? "";
export const speakerId = () => localStorage.getItem(SPEAKER) ?? "";

export const canPickSpeaker = () => typeof (window.HTMLMediaElement?.prototype as any)?.setSinkId === "function";

function keep(key: string, id: string) {
  if (id) localStorage.setItem(key, id); else localStorage.removeItem(key);
  window.dispatchEvent(new CustomEvent("audio-devices", { detail: key === MIC ? "mic" : "speaker" }));
}
export const setMic = (id: string) => keep(MIC, id);
export const setSpeaker = (id: string) => keep(SPEAKER, id);

/** Open the picked microphone; one that has since been unplugged gives way to the default. */
export async function openMic(audio: MediaTrackConstraints): Promise<MediaStream> {
  const id = micId();
  if (id) {
    try {
      return await navigator.mediaDevices.getUserMedia({ audio: { ...audio, deviceId: { exact: id } } });
    } catch (e) {
      const name = (e as DOMException)?.name;
      if (name !== "OverconstrainedError" && name !== "NotFoundError") throw e;
    }
  }
  return navigator.mediaDevices.getUserMedia({ audio });
}

/** Send what this plays to the picked speakers. One that is gone, or a web view that can't, plays on the default. */
export async function route(out: AudioContext | HTMLMediaElement) {
  const set = (out as any).setSinkId;
  if (typeof set !== "function") return;
  try { await set.call(out, speakerId()); } catch { /* unplugged: the default */ }
}

export interface Device { id: string; label: string }

/** The microphones and speakers there are. Their names are only told once the microphone has been allowed,
 * so it is opened for a moment when they come back blank. */
export async function list(): Promise<{ mics: Device[]; speakers: Device[] }> {
  const media = navigator.mediaDevices;
  if (!media?.enumerateDevices) return { mics: [], speakers: [] };
  let all = await media.enumerateDevices();
  if (all.some((d) => d.kind === "audioinput") && all.every((d) => !d.label)) {
    try {
      (await media.getUserMedia({ audio: true })).getTracks().forEach((t) => t.stop());
      all = await media.enumerateDevices();
    } catch { /* not allowed: they stay nameless */ }
  }
  const of = (kind: string, word: string) => all
    .filter((d) => d.kind === kind && d.deviceId && d.deviceId !== "default" && d.deviceId !== "communications")
    .map((d, i) => ({ id: d.deviceId, label: d.label || `${word} ${i + 1}` }));
  return { mics: of("audioinput", "Microphone"), speakers: of("audiooutput", "Speakers") };
}
