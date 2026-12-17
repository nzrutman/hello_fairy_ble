/** Estimated local motion only; no device timing or readback claims.
 * Generated with aurora@aurora-smart-home (ha-integration-dev skill)
 * https://github.com/tonylofgren/aurora-smart-home
 */
export function estimateMovement(
  frames,
  width,
  settings,
  elapsed,
  animation = false,
  height = 20,
) {
  const cycle = 6000 - Math.max(0, Math.min(100, settings.speed)) * 45;
  const phase = Math.max(0, elapsed) / cycle;
  const movement = settings.movement;
  const frameIndex = animation ? Math.floor(phase * 2) % frames.length : 0;
  const source = frames[frameIndex] || frames[0];
  const pixels = source.slice();
  let opacity = Math.max(0, Math.min(100, settings.brightness)) / 100;
  if (movement === "blink" && !animation) opacity *= phase % 1 < 0.5 ? 1 : 0;
  if (movement === "breathe")
    opacity *= animation
      ? Math.sin(((phase * 2) % 1) * Math.PI) ** 2
      : (1 + Math.cos(phase * 2 * Math.PI)) / 2;
  const direction = movement.replace("loop_", "");
  if (["up", "down", "left", "right"].includes(direction)) {
    const tile = height;
    const distance = Math.floor(
      (phase % 1) * (movement.startsWith("loop_") ? tile : tile * 2),
    );
    const dx =
      direction === "left" ? -distance : direction === "right" ? distance : 0;
    const dy =
      direction === "up" ? -distance : direction === "down" ? distance : 0;
    for (let y = 0; y < tile; y++)
      for (let x = 0; x < width; x++) {
        let sx = (x % tile) - dx,
          sy = y - dy;
        if (movement.startsWith("loop_")) {
          sx = ((sx % tile) + tile) % tile;
          sy = ((sy % tile) + tile) % tile;
        }
        pixels[y * width + x] =
          sx >= 0 && sx < tile && sy >= 0 && sy < tile
            ? source[sy * width + Math.floor(x / tile) * tile + sx]
            : 254;
      }
  }
  return { pixels, opacity };
}
