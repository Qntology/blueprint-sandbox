// 화면 언어 (한국어 · 영어 · 중국어 · 일본어 · 프랑스어 · 스페인어 · 독일어 · 러시아어).
// 백엔드(`get_language` · `set_language`)가 정하고 두 창이 `language_changed` 로 따라갑니다.
// React 밖(invoke 감싸기 · 숫자 · 시각 꼴)도 쓰므로 모듈 변수로 둡니다.
export type Lang = "ko" | "en" | "zh" | "ja" | "fr" | "es" | "de" | "ru";

export const ALL_LANGS: { code: Lang; flag: string; label: string }[] = [
  { code: "ko", flag: "🇰🇷", label: "한국어" },
  { code: "en", flag: "🇺🇸", label: "English" },
  { code: "zh", flag: "🇨🇳", label: "中文" },
  { code: "ja", flag: "🇯🇵", label: "日本語" },
  { code: "fr", flag: "🇫🇷", label: "Français" },
  { code: "es", flag: "🇪🇸", label: "Español" },
  { code: "de", flag: "🇩🇪", label: "Deutsch" },
  { code: "ru", flag: "🇷🇺", label: "Русский" },
];

const LOCALES: Record<Lang, string> = {
  ko: "ko-KR",
  en: "en-GB",
  zh: "zh-CN",
  ja: "ja-JP",
  fr: "fr-FR",
  es: "es-ES",
  de: "de-DE",
  ru: "ru-RU",
};

let current: Lang = "ko";
const listeners = new Set<(l: Lang) => void>();

export function getLang(): Lang {
  return current;
}

/** 화면 언어만 바꿉니다 (백엔드에 남기는 것은 `useLangControl().choose`) */
export function applyLang(l: Lang) {
  if (l === current) return;
  current = l;
  document.documentElement.lang = l;
  listeners.forEach((f) => f(l));
}

export function onLang(f: (l: Lang) => void): () => void {
  listeners.add(f);
  return () => listeners.delete(f);
}

/** React 밖에서 쓰는 두 언어 글 (한국어, 영어) */
export function tr(ko: string, en: string): string {
  return current === "en" ? en : ko;
}

/** 시각 꼴의 지역 */
export function locale(): string {
  return LOCALES[current] ?? "ko-KR";
}
