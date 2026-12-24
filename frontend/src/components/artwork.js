import { $ } from "./dom.js";
import { stops } from "../features/spectrum/plot.js";

export function renderArtwork() {
  // A folded spectrum ribbon. Each strand shares endpoints but follows its own curve.
  const strands = Array.from({ length: 48 }, (_, index) => {
    const phase = index / 47;
    const points = Array.from({ length: 151 }, (_, j) => {
      const x = j / 150;
      const envelope = Math.sin(Math.PI * x) ** 1.5;
      const y = 72 + envelope * (57 * Math.sin(11 * x + 3.6 * phase - 1.65)
        + 15 * Math.sin(16 * x - 2 * phase));
      return j * 4 + "," + y.toFixed(2);
    });
    return `<polyline points="${points.join(" ")}"/>`;
  });
  $("#wave").innerHTML = `<defs>
    <linearGradient id="rainbow">${stops}</linearGradient>
    <linearGradient id="fade"><stop stop-color="white" stop-opacity="0"/>
    <stop offset=".18" stop-color="white"/><stop offset=".82" stop-color="white"/>
    <stop offset="1" stop-color="white" stop-opacity="0"/></linearGradient>
    <mask id="edges" x="-10%" y="-50%" width="120%" height="200%">
      <rect y="-75" width="600" height="300" fill="url(#fade)"/>
    </mask></defs>
    <g mask="url(#edges)" fill="none" stroke="url(#rainbow)" stroke-width="1.3" stroke-opacity=".81">${strands.join("")}</g>`;
  $(".plot").innerHTML = [6,10,17,34,42,25,12,9,14,25,31,23,13,8,5]
    .map((height, j) => `<i style="--j:${j};height:${height}px"></i>`).join("");
  $(".fan").innerHTML = Array.from({ length: 5 }, (_, i) => `<i style="--n:${i}"></i>`).join("");
}
