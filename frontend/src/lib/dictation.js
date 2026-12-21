// Ovozni matnga o'tkazish — brauzerning o'zi orqali (OpenAI kaliti bo'lmaganda zaxira yo'l).
// Chrome/Edge/Safari'da ishlaydi; kalit kerak emas. Tovush brauzer ishlab chiqaruvchisining xizmatida taniladi.
import { get } from "@/lib/api";

let sttPromise = null;
/** Serverda ovoz→matn (OpenAI) sozlanganmi. Bir daqiqa eslab qolinadi. */
export function serverStt() {
  if (!sttPromise) {
    sttPromise = get("/api/me").then((r) => !!(r && r.stt)).catch(() => true);
    setTimeout(() => { sttPromise = null; }, 60000);
  }
  return sttPromise;
}

export function dictationSupported() {
  return typeof window !== "undefined" && !!(window.SpeechRecognition || window.webkitSpeechRecognition);
}

const ERR = {
  "not-allowed": "Mikrofonga ruxsat berilmadi. Brauzer sozlamalaridan ruxsat bering.",
  "service-not-allowed": "Bu brauzerda ovozni tanish o'chirilgan.",
  "audio-capture": "Mikrofon topilmadi.",
  "network": "Ovozni tanish xizmatiga ulanib bo'lmadi (internetni tekshiring).",
  "language-not-supported": "Bu brauzer o'zbek tilidagi ovozni tanimaydi. Chrome'da urinib ko'ring yoki matn bilan yozing.",
};

/** Diktovkani boshlaydi. -> to'xtatish funksiyasi. onText(matn) har tugallangan gapda chaqiriladi. */
export function startDictation({ lang = "uz-UZ", onText, onEnd, onError }) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const r = new SR();
  r.lang = lang; r.continuous = true; r.interimResults = false; r.maxAlternatives = 1;
  let failed = false;
  r.onresult = (ev) => {
    for (let i = ev.resultIndex; i < ev.results.length; i++) {
      const res = ev.results[i];
      if (res.isFinal && res[0] && res[0].transcript.trim()) onText(res[0].transcript.trim());
    }
  };
  r.onerror = (ev) => {
    if (ev.error === "no-speech" || ev.error === "aborted") return;
    failed = true;
    onError(ERR[ev.error] || "Ovozni tanib bo'lmadi, qayta urinib ko'ring.");
  };
  r.onend = () => onEnd(failed);
  r.start();
  return { stop: () => { try { r.stop(); } catch {} }, abort: () => { try { r.abort(); } catch {} } };
}
