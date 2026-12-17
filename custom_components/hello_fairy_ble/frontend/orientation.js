/** Installation transforms; clockwise rotation followed by flips (ha-integration-dev skill).
 * https://github.com/tonylofgren/aurora-smart-home
 */
// Edge columns/rows that cannot be seen (a shortened curtain, a window frame),
// counted in artwork coordinates, before rotation and flips.
export const HIDE_KEYS = ["hide_left", "hide_right", "hide_top", "hide_bottom"];

function hidden(orientation = {}) {
  const h = Object.fromEntries(HIDE_KEYS.map((k) => [k, orientation[k] ?? 0]));
  if (
    Object.values(h).some((n) => !Number.isInteger(n) || n < 0 || n > 19) ||
    h.hide_left + h.hide_right > 19 ||
    h.hide_top + h.hide_bottom > 19
  )
    throw new Error("Invalid hidden curtain edges.");
  return h;
}

function visibleBounds(orientation) {
  const h = hidden(orientation);
  return [h.hide_left, h.hide_top, 20 - h.hide_right, 20 - h.hide_bottom];
}

/** Largest rectangle of visible LEDs, favoring the leftmost on ties. */
export function visibleArea(orientations = [{}]) {
  const tiles = orientations.length ? orientations : [{}];
  const bounds = tiles.map((o) => visibleBounds(o ?? {}));
  let best = { x: 0, y: 0, width: 0, height: 0 };
  bounds.forEach(([left, top, right, bottom], start) => {
    const x = start * 20 + left;
    for (let end = start; end < bounds.length; end++) {
      if (end > start) {
        const [nextLeft, nextTop, nextRight, nextBottom] = bounds[end];
        if (right !== 20 || nextLeft !== 0) break;
        top = Math.max(top, nextTop);
        bottom = Math.min(bottom, nextBottom);
        if (top >= bottom) break;
        right = nextRight;
      }
      const width = end * 20 + right - x,
        height = bottom - top;
      if (width * height > best.width * best.height)
        best = { x, y: top, width, height };
    }
  });
  return best;
}

export function transformCurtain(frame, orientation = {}) {
  if (!Array.isArray(frame) || frame.length !== 400)
    throw new Error("Orientation needs a complete 20×20 curtain frame.");
  const { rotation = 0, flip_h = false, flip_v = false } = orientation;
  if (
    ![0, 90, 180, 270].includes(rotation) ||
    typeof flip_h !== "boolean" ||
    typeof flip_v !== "boolean"
  )
    throw new Error("Invalid curtain orientation.");
  const [left, top, right, bottom] = visibleBounds(orientation);
  const result = Array(400).fill(254);
  frame.forEach((color, i) => {
    let x = i % 20,
      y = Math.floor(i / 20);
    if (x < left || x >= right || y < top || y >= bottom) return;
    for (let t = 0; t < rotation / 90; t++) [x, y] = [19 - y, x];
    if (flip_h) x = 19 - x;
    if (flip_v) y = 19 - y;
    result[y * 20 + x] = color;
  });
  return result;
}
