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

/** Visible {x, y, width, height} of curtains placed left to right. */
export function visibleArea(orientations = [{}]) {
  const list = (orientations.length ? orientations : [{}]).map((o) =>
    hidden(o || {}),
  );
  const x = list[0].hide_left,
    y = Math.max(...list.map((h) => h.hide_top)),
    right = list.length * 20 - list[list.length - 1].hide_right,
    bottom = 20 - Math.max(...list.map((h) => h.hide_bottom));
  return { x, y, width: right - x, height: Math.max(1, bottom - y) };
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
  const view = visibleArea([orientation]);
  const result = Array(400).fill(254);
  frame.forEach((color, i) => {
    let x = i % 20,
      y = Math.floor(i / 20);
    // Hidden LEDs stay off.
    if (
      x < view.x ||
      y < view.y ||
      x >= view.x + view.width ||
      y >= view.y + view.height
    )
      return;
    for (let t = 0; t < rotation / 90; t++) [x, y] = [19 - y, x];
    if (flip_h) x = 19 - x;
    if (flip_v) y = 19 - y;
    result[y * 20 + x] = color;
  });
  return result;
}
