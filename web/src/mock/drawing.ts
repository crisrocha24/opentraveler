// A3 drawing of the sample bracket for VITE_MOCK=1. Balloons are <g> elements
// carrying data-balloon and data-characteristic-id, the same hooks the
// drawing tab looks for in a real drawing.svg.

import type { Draft } from "../types";

const S = 1.5; // drawing scale, sheet mm per part mm
const INK = "#1b1f24";

function arrow(x: number, y: number, dir: "l" | "r" | "u" | "d") {
  const a = 2.2, b = 0.8;
  const p = { l: [x + a, y - b, x + a, y + b], r: [x - a, y - b, x - a, y + b], u: [x - b, y + a, x + b, y + a], d: [x - b, y - a, x + b, y - a] }[dir];
  return `<path d="M${x},${y} L${p[0]},${p[1]} L${p[2]},${p[3]} Z" fill="${INK}"/>`;
}

function balloon(n: number, charId: string, x: number, y: number, lx: number, ly: number) {
  return `<g class="balloon" data-balloon="${n}" data-characteristic-id="${charId}">
    <line x1="${lx}" y1="${ly}" x2="${x}" y2="${y}" stroke="${INK}" stroke-width="0.25"/>
    <circle cx="${x}" cy="${y}" r="4.2" fill="#fff" stroke="${INK}" stroke-width="0.35"/>
    <text x="${x}" y="${y + 1.4}" font-size="4" text-anchor="middle">${n}</text></g>`;
}

/** Horizontal dimension between x1 and x2 at height y, extension lines from ey. */
function dimH(x1: number, x2: number, y: number, ey: number, text: string) {
  const ext = (x: number) => `<line x1="${x}" y1="${ey}" x2="${x}" y2="${y + (y < ey ? -1.5 : 1.5)}" stroke="${INK}" stroke-width="0.18"/>`;
  return `${ext(x1)}${ext(x2)}<line x1="${x1}" y1="${y}" x2="${x2}" y2="${y}" stroke="${INK}" stroke-width="0.18"/>
    ${arrow(x1, y, "l")}${arrow(x2, y, "r")}
    <text x="${(x1 + x2) / 2}" y="${y - 1.2}" font-size="3.5" text-anchor="middle">${text}</text>`;
}

/** Vertical dimension between y1 (top) and y2 at x, extension lines from ex. */
function dimV(y1: number, y2: number, x: number, ex: number, text: string) {
  const ext = (y: number) => `<line x1="${ex}" y1="${y}" x2="${x + (x < ex ? -1.5 : 1.5)}" y2="${y}" stroke="${INK}" stroke-width="0.18"/>`;
  const my = (y1 + y2) / 2;
  return `${ext(y1)}${ext(y2)}<line x1="${x}" y1="${y1}" x2="${x}" y2="${y2}" stroke="${INK}" stroke-width="0.18"/>
    ${arrow(x, y1, "u")}${arrow(x, y2, "d")}
    <text x="${x - 1.2}" y="${my}" font-size="3.5" text-anchor="middle" transform="rotate(-90 ${x - 1.2} ${my})">${text}</text>`;
}

export function sampleSvg(d: Draft): string {
  // Top view (X right, Y up), origin at part (0,0)
  const tx = (x: number) => 45 + x * S, ty = (y: number) => 165 - y * S;
  // Front view (X right, Z up)
  const fx = tx, fz = (z: number) => 240 - z * S;
  // Right view (looking from +X: Y right-to-left becomes left-to-right, Z up)
  const rx = (y: number) => 300 + y * S, rz = fz;

  const L = `stroke="${INK}" stroke-width="0.5" fill="none"`;
  const H = `stroke="${INK}" stroke-width="0.25" stroke-dasharray="2 1" fill="none"`;
  const C = `stroke="${INK}" stroke-width="0.18" stroke-dasharray="6 1.5 1 1.5" fill="none"`;
  const holes = [[15, 65, 4.25], [105, 65, 4.25], [30, 25, 3.3], [90, 25, 3.3]];

  const top = `
    <rect x="${tx(0)}" y="${ty(80)}" width="${120 * S}" height="${80 * S}" ${L}/>
    <line x1="${tx(0)}" y1="${ty(50)}" x2="${tx(120)}" y2="${ty(50)}" ${L}/>
    <rect x="${tx(40)}" y="${ty(37)}" width="${40 * S}" height="${24 * S}" rx="${3 * S}" ${L}/>
    ${holes.map(([x, y, r]) => `<circle cx="${tx(x)}" cy="${ty(y)}" r="${r * S}" ${L}/>
      <line x1="${tx(x) - r * S - 2}" y1="${ty(y)}" x2="${tx(x) + r * S + 2}" y2="${ty(y)}" ${C}/>
      <line x1="${tx(x)}" y1="${ty(y) - r * S - 2}" x2="${tx(x)}" y2="${ty(y) + r * S + 2}" ${C}/>`).join("")}
    <line x1="${tx(108)}" y1="${ty(25) - 2.5 * S}" x2="${tx(120)}" y2="${ty(25) - 2.5 * S}" ${H}/>
    <line x1="${tx(108)}" y1="${ty(25) + 2.5 * S}" x2="${tx(120)}" y2="${ty(25) + 2.5 * S}" ${H}/>
    ${dimH(tx(0), tx(120), ty(80) - 12, ty(80), "120.00 ±0.10")}
    ${dimV(ty(80), ty(0), tx(0) - 12, tx(0), "80.00 ±0.10")}
    ${dimH(tx(0), tx(30), ty(0) + 10, ty(0), "30.00 ±0.05")}
    <text x="${tx(105) + 8}" y="${ty(65) - 9}" font-size="3.5">2X Ø8.50 +0.10/0 THRU</text>
    <text x="${tx(90) + 7}" y="${ty(25) + 11}" font-size="3.5">2X Ø6.60 +0.10/0 THRU</text>
    <text x="${tx(60)}" y="${ty(25) + 1.2}" font-size="3.5" text-anchor="middle">24.00 ±0.05</text>
    <text x="${tx(60)}" y="${ty(80) - 22}" font-size="4" text-anchor="middle" font-weight="600">TOP</text>`;

  const front = `
    <path d="M${fx(0)},${fz(0)} L${fx(120)},${fz(0)} L${fx(120)},${fz(25)} L${fx(0)},${fz(25)} Z" ${L}/>
    <line x1="${fx(40)}" y1="${fz(19)}" x2="${fx(80)}" y2="${fz(19)}" ${H}/>
    <line x1="${fx(40)}" y1="${fz(19)}" x2="${fx(40)}" y2="${fz(25)}" ${H}/>
    <line x1="${fx(80)}" y1="${fz(19)}" x2="${fx(80)}" y2="${fz(25)}" ${H}/>
    ${[30, 90].map((x) => `<line x1="${fx(x - 3.3)}" y1="${fz(0)}" x2="${fx(x - 3.3)}" y2="${fz(25)}" ${H}/><line x1="${fx(x + 3.3)}" y1="${fz(0)}" x2="${fx(x + 3.3)}" y2="${fz(25)}" ${H}/>`).join("")}
    ${dimV(fz(25), fz(0), fx(120) + 12, fx(120), "25.00 ±0.05")}
    ${dimV(fz(25), fz(19), fx(80) + 8, fx(80), "6.00 ±0.02")}
    <text x="${fx(60)}" y="${fz(0) + 12}" font-size="4" text-anchor="middle" font-weight="600">FRONT</text>`;

  const right = `
    <path d="M${rx(0)},${rz(0)} L${rx(80)},${rz(0)} L${rx(80)},${rz(15)} L${rx(50)},${rz(15)} L${rx(50)},${rz(25)} L${rx(0)},${rz(25)} Z" ${L}/>
    <circle cx="${rx(25)}" cy="${rz(20)}" r="${3 * S}" ${L}/>
    <circle cx="${rx(25)}" cy="${rz(20)}" r="${2.5 * S}" stroke="${INK}" stroke-width="0.25" fill="none" stroke-dasharray="7 1.2"/>
    ${dimV(rz(15), rz(0), rx(80) + 10, rx(80), "15.00 ±0.05")}
    <text x="${rx(25) - 6}" y="${rz(25) - 16}" font-size="3.5">M6x1.0-6H ↧12</text>
    <text x="${rx(40)}" y="${rz(0) + 12}" font-size="4" text-anchor="middle" font-weight="600">RIGHT</text>`;

  const balloons = [
    balloon(1, "C001", tx(84), ty(80) - 18, tx(78), ty(80) - 12),
    balloon(2, "C002", tx(0) - 20, ty(28), tx(0) - 12, ty(32)),
    balloon(3, "C003", fx(120) + 22, fz(17), fx(120) + 12, fz(14)),
    balloon(4, "C004", rx(80) + 20, rz(11), rx(80) + 10, rz(8)),
    balloon(5, "C005", tx(105) + 50, ty(65) - 16, tx(105) + 40, ty(65) - 11),
    balloon(6, "C006", tx(90) + 50, ty(25) + 16, tx(90) + 42, ty(25) + 11),
    balloon(7, "C007", fx(80) + 18, fz(30), fx(80) + 9, fz(24)),
    balloon(8, "C008", tx(60), ty(25) - 10, tx(60), ty(25) - 2),
    balloon(9, "C009", tx(15) - 2, ty(0) + 20, tx(15), ty(0) + 11),
    balloon(10, "C010", rx(25) + 26, rz(25) - 22, rx(25) + 22, rz(25) - 17),
  ];

  const tb = (x: number, y: number, w: number, h: number, label: string, value: string, size = 4) =>
    `<rect x="${x}" y="${y}" width="${w}" height="${h}" stroke="${INK}" stroke-width="0.35" fill="none"/>
     <text x="${x + 1.5}" y="${y + 3}" font-size="2.2" fill="#555">${label}</text>
     <text x="${x + 1.5}" y="${y + h - 2}" font-size="${size}">${value}</text>`;

  const p = d.part;
  const title = `
    ${tb(250, 254, 160, 12, "TITLE", p.description.toUpperCase(), 5)}
    ${tb(250, 266, 60, 10, "PART NUMBER", p.part_number)}
    ${tb(310, 266, 20, 10, "REV", p.revision)}
    ${tb(330, 266, 40, 10, "MATERIAL", p.material ?? "—")}
    ${tb(370, 266, 40, 10, "FINISH", p.finish ?? "—")}
    ${tb(250, 276, 40, 10, "SCALE", "1.5:1")}
    ${tb(290, 276, 30, 10, "SHEET", d.drawing.sheet)}
    ${tb(320, 276, 90, 10, "UNLESS NOTED", "mm, ±0.10, angles ±0.5°", 3.2)}`;

  const notes = `
    <text x="20" y="262" font-size="3.5" font-weight="600">NOTES</text>
    <text x="20" y="268" font-size="3.2">1. Break sharp edges 0.2-0.4.</text>
    <text x="20" y="273" font-size="3.2">2. ${p.finish ?? "No finish"} after machining.</text>
    <text x="20" y="278" font-size="3.2">3. Ballooned characteristics per inspection plan.</text>`;

  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 420 297" width="420mm" height="297mm"
    font-family="Helvetica, Arial, sans-serif" fill="${INK}">
    <rect x="0" y="0" width="420" height="297" fill="#fff"/>
    <rect x="10" y="10" width="400" height="277" stroke="${INK}" stroke-width="0.7" fill="none"/>
    <g>${top}${front}${right}</g>
    ${balloons.join("")}
    ${notes}${title}
  </svg>`;
}
