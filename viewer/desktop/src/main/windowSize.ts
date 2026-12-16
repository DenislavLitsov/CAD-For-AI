/** Bound initial sizes in device-independent pixels before the compositor sees the window. */
const preferred = {
  projects: { width: 990, height: 735 },
  model: { width: 1400, height: 900 },
};

type Size = { width: number; height: number };

export function windowSize(view: keyof typeof preferred, area: Size) {
  // Work area excludes the taskbar. Leave space for the title, borders and
  // application menu too. Wayland can reject a surface larger than its output.
  const fit = (value: number, limit: number, margin: number) =>
    Number.isFinite(limit) && limit > 0 ? Math.max(1, Math.min(value, Math.floor(limit) - margin)) : value;
  const width = fit(preferred[view].width, area.width, 32);
  const height = fit(preferred[view].height, area.height, 80);
  return { width, height, minWidth: Math.min(width, 480), minHeight: Math.min(height, 460) };
}
