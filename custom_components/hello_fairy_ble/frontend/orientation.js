/** Installation transforms; clockwise rotation followed by flips (ha-integration-dev skill).
 * https://github.com/tonylofgren/aurora-smart-home
 */
// Edge columns/rows that cannot be seen (a shortened curtain, a window frame),
// counted in artwork coordinates, before rotation and flips.
export const HIDE_KEYS = ["hide_left", "hide_right", "hide_top", "hide_bottom"];

function hidden(orientation = {}, width = 20, height = 20) {
  const h = Object.fromEntries(HIDE_KEYS.map((k) => [k, orientation[k] ?? 0]));
  const maxX = width - 1,
    maxY = height - 1;
  if (
    !Number.isInteger(h.hide_left) ||
    !Number.isInteger(h.hide_right) ||
    !Number.isInteger(h.hide_top) ||
    !Number.isInteger(h.hide_bottom) ||
    h.hide_left < 0 ||
    h.hide_left > maxX ||
    h.hide_right < 0 ||
    h.hide_right > maxX ||
    h.hide_top < 0 ||
    h.hide_top > maxY ||
    h.hide_bottom < 0 ||
    h.hide_bottom > maxY ||
    h.hide_left + h.hide_right > maxX ||
    h.hide_top + h.hide_bottom > maxY
  )
    throw new Error("Invalid hidden curtain edges.");
  return h;
}

function visibleBounds(orientation, width = 20, height = 20) {
  const h = hidden(orientation, width, height);
  return [
    h.hide_left,
    h.hide_top,
    width - h.hide_right,
    height - h.hide_bottom,
  ];
}

/** Largest rectangle of visible LEDs, favoring the leftmost on ties. */
export function visibleArea(
  orientations = [{}],
  tileWidth = 20,
  tileHeight = 20,
) {
  const tiles = orientations.length ? orientations : [{}];
  const bounds = tiles.map((o) =>
    visibleBounds(o ?? {}, tileWidth, tileHeight),
  );
  let best = { x: 0, y: 0, width: 0, height: 0 };
  bounds.forEach(([left, top, right, bottom], start) => {
    const x = start * tileWidth + left;
    for (let end = start; end < bounds.length; end++) {
      if (end > start) {
        const [nextLeft, nextTop, nextRight, nextBottom] = bounds[end];
        if (right !== tileWidth || nextLeft !== 0) break;
        top = Math.max(top, nextTop);
        bottom = Math.min(bottom, nextBottom);
        if (top >= bottom) break;
        right = nextRight;
      }
      const width = end * tileWidth + right - x,
        height = bottom - top;
      if (width * height > best.width * best.height)
        best = { x, y: top, width, height };
    }
  });
  return best;
}

export function transformCurtain(frame, orientation = {}) {
  const size =
    Array.isArray(frame) && frame.length === 900
      ? 30
      : Array.isArray(frame) && frame.length === 400
        ? 20
        : 0;
  if (!size)
    throw new Error(
      "Orientation needs a complete 20×20 or 30×30 curtain frame.",
    );
  const { rotation = 0, flip_h = false, flip_v = false } = orientation;
  if (
    ![0, 90, 180, 270].includes(rotation) ||
    typeof flip_h !== "boolean" ||
    typeof flip_v !== "boolean"
  )
    throw new Error("Invalid curtain orientation.");
  const [left, top, right, bottom] = visibleBounds(orientation, size, size);
  const last = size - 1;
  const result = Array(size * size).fill(254);
  frame.forEach((color, i) => {
    let x = i % size,
      y = Math.floor(i / size);
    if (x < left || x >= right || y < top || y >= bottom) return;
    for (let t = 0; t < rotation / 90; t++) [x, y] = [last - y, x];
    if (flip_h) x = last - x;
    if (flip_v) y = last - y;
    result[y * size + x] = color;
  });
  return result;
}
