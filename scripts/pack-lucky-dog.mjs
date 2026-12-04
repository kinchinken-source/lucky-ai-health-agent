// Slice the supplied PNG into an alpha atlas without repainting the character.
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(new URL("../frontend/package.json", import.meta.url));
const { chromium } = require("playwright");
const source = new URL("../docs/valley/assets/lucky-dog-frames.png", import.meta.url);
const directory = new URL("../frontend/src/assets/valley/", import.meta.url);
const browser = await chromium.launch({ executablePath: process.env.LUCKY_BROWSER_EXECUTABLE });

try {
  const page = await browser.newPage();
  const files = await page.evaluate(async (png) => {
    const sheet = new Image();
    sheet.src = "data:image/png;base64," + png;
    await sheet.decode();
    if (sheet.width !== 1049 || sheet.height !== 1499) {
      throw new Error("The cut grid expects the supplied 1049 × 1499 sheet");
    }

    const columns = [0, 175, 350, 525, 700, 875, 1049];
    const rows = [0, 190, 385, 580, 760, 930, 1105, 1290, 1499];
    const ground = [175, 363, 550, 736, 918, 1086, 1266, 1456];
    const rowForPose = [0, 2, 3, 1, 4, 5, 6, 7]; // idle, sit, walk, run, sleep, happy, pet, reward
    const cell = 192;

    function frameAt(row, column) {
      const x = columns[column];
      const y = rows[row];
      const width = columns[column + 1] - x;
      const height = rows[row + 1] - y;
      const frame = new OffscreenCanvas(width, height);
      const context = frame.getContext("2d");
      context.drawImage(sheet, x, y, width, height, 0, 0, width, height);
      const image = context.getImageData(0, 0, width, height);
      const pixels = image.data;
      const visited = new Uint8Array(width * height);
      const queue = [];

      function visit(px, py) {
        if (px < 0 || py < 0 || px >= width || py >= height) return;
        const index = py * width + px;
        if (visited[index]) return;
        visited[index] = 1;
        const offset = index * 4;
        const red = pixels[offset];
        const green = pixels[offset + 1];
        const blue = pixels[offset + 2];
        const lowest = Math.min(red, green, blue);
        if (lowest >= 228 && Math.max(red, green, blue) - lowest <= 12) {
          pixels[offset + 3] = 0;
          queue.push(index);
        }
      }

      // Key only exterior-connected light gray. The pale fur stays opaque.
      for (let px = 0; px < width; px++) {
        visit(px, 0);
        visit(px, height - 1);
      }
      for (let py = 0; py < height; py++) {
        visit(0, py);
        visit(width - 1, py);
      }
      for (let i = 0; i < queue.length; i++) {
        const px = queue[i] % width;
        const py = Math.floor(queue[i] / width);
        for (let dy = -1; dy <= 1; dy++) {
          for (let dx = -1; dx <= 1; dx++) visit(px + dx, py + dy);
        }
      }

      context.putImageData(image, 0, 0);
      return frame;
    }

    const atlas = new OffscreenCanvas(6 * cell, 8 * cell);
    const context = atlas.getContext("2d");
    rowForPose.forEach((sourceRow, destinationRow) => {
      for (let column = 0; column < 6; column++) {
        const frame = frameAt(sourceRow, column);
        const target = new OffscreenCanvas(cell, cell);
        target.getContext("2d").drawImage(
          frame,
          Math.floor((cell - frame.width) / 2),
          cell - 11 - (ground[sourceRow] - rows[sourceRow]),
        );
        context.drawImage(target, column * cell, destinationRow * cell);
      }
    });

    const mark = new OffscreenCanvas(96, 96);
    const markContext = mark.getContext("2d");
    // The seated frame reads well in a square badge, including the full silhouette.
    markContext.imageSmoothingEnabled = false;
    markContext.drawImage(frameAt(2, 2), 8, 11, 159, 159, 5, 5, 86, 86);

    async function encode(canvas) {
      const blob = await canvas.convertToBlob({ type: "image/png" });
      return await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(",")[1]);
        reader.onerror = reject;
        reader.readAsDataURL(blob);
      });
    }
    return { atlas: await encode(atlas), mark: await encode(mark) };
  }, readFileSync(source).toString("base64"));

  writeFileSync(new URL("dog-sprites.png", directory), Buffer.from(files.atlas, "base64"));
  writeFileSync(new URL("lucky-mark.png", directory), Buffer.from(files.mark, "base64"));
} finally {
  await browser.close();
}
