/** Bleu nuit, blanc, bleu d'accent : contrastes au niveau AA, zones tactiles de 44 points au moins. */
export const color = {
  night: "#0f1f3d",
  accent: "#1d4ed8",
  accentBg: "#e8efff",
  surface: "#ffffff",
  background: "#f3f5f9",
  text: "#111827",
  muted: "#4b5563",
  line: "#d5dae3",
  danger: "#b42318",
  dangerBg: "#fdecea",
  success: "#166534",
  successBg: "#e7f6ec",
  warning: "#8a4b00",
  warningBg: "#fff4dc",
};

export const tones: Record<string, { fg: string; bg: string }> = {
  neutral: { fg: color.muted, bg: "#eceff4" },
  info: { fg: color.accent, bg: color.accentBg },
  waiting: { fg: color.warning, bg: color.warningBg },
  success: { fg: color.success, bg: color.successBg },
  danger: { fg: color.danger, bg: color.dangerBg },
};

export const space = { xs: 4, s: 8, m: 12, l: 16, xl: 24 };
