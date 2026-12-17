/** Original pixel patterns. Generated with aurora@aurora-smart-home
 * (ha-integration-dev skill) https://github.com/tonylofgren/aurora-smart-home */
export const PATTERNS = [
  ["heart", "Heart"],
  ["tree", "Tree"],
  ["snowflake", "Snowflake"],
  ["arrow", "Arrow"],
  ["rainbow", "Rainbow"],
  ["stripes", "Stripes"],
  ["smile", "Smile"],
  ["checker", "Checkerboard"],
];
export function makePattern(name, width, color = 0, height = 20) {
  if (
    !PATTERNS.some(([id]) => id === name) ||
    !Number.isInteger(width) ||
    !Number.isInteger(height) ||
    ![20, 30].includes(height) ||
    width < height ||
    width > height * 8 ||
    width % height
  )
    throw new Error("Unknown pattern or canvas size.");
  const scale = height / 20;
  return Array.from({ length: width * height }, (_, i) => {
    const x = i % width,
      y = Math.floor(i / width),
      u = (x % height) / scale,
      v = y / scale,
      cx = u - 9.5,
      cy = v - 9.5;
    if (name === "rainbow") return Math.round((x / (width - 1)) * 180);
    if (name === "stripes")
      return Math.floor(y / Math.round(2 * scale)) % 2 === 0 ? color : 254;
    if (name === "checker")
      return (Math.floor(x / Math.round(3 * scale)) +
        Math.floor(y / Math.round(3 * scale))) %
        2
        ? color
        : 254;
    if (name === "heart")
      return (u - 6) ** 2 + (v - 6) ** 2 < 16 ||
        (u - 13) ** 2 + (v - 6) ** 2 < 16 ||
        (v >= 7 && v <= 16 && Math.abs(cx) < (17 - v) * 0.85)
        ? color
        : 254;
    if (name === "tree")
      return v >= 2 && v < 16 && Math.abs(cx) < (v - 1) * 0.55
        ? 60
        : v >= 16 && v <= 18 && Math.abs(cx) < 2
          ? 15
          : 254;
    if (name === "arrow")
      return (Math.abs(cy) < 1.5 && u >= 3 && u <= 15) ||
        (u >= 9 && u <= 16 && Math.abs(Math.abs(cy) - (16 - u)) < 1)
        ? color
        : 254;
    if (name === "snowflake")
      return (Math.abs(cx) < 1 && v >= 2 && v <= 17) ||
        (Math.abs(cy) < 1 && u >= 2 && u <= 17) ||
        (Math.abs(Math.abs(cx) - Math.abs(cy)) < 0.8 && Math.abs(cx) < 7)
        ? 255
        : 254;
    return ((Math.abs(u - 5) < 0.6 || Math.abs(u - 14) < 0.6) &&
      v >= 5 &&
      v <= 7) ||
      (v >= 12 &&
        v <= 15 &&
        Math.abs(cx) < 6 &&
        Math.abs(v - (16 - Math.abs(cx) * 0.4)) < 1.2)
      ? 30
      : 254;
  });
}
