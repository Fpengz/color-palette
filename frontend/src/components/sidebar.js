import { $ } from "./dom.js";

export const narrow = matchMedia("(max-width: 760px)");

export function toggleRail() {
  const toggled = document.body.classList.toggle("toggle");
  $("main").inert = narrow.matches && toggled;
  ($("#expand").offsetWidth ? $("#expand") : $("#collapse")).focus();
}
$("#scrim").onclick = $("#collapse").onclick = $("#expand").onclick = toggleRail;
narrow.addEventListener("change", () => {
  document.body.classList.remove("toggle");
  $("main").inert = false;
});
if (!/Mac|iPhone|iPad/.test(navigator.platform)) {
  $("#skillKey").textContent = "Ctrl K";
  $("#newKey").textContent = "⇧ Ctrl O";
}

// On a phone the sidebar covers the page, so close it before showing something else.
export function hideMobile() {
  if (narrow.matches) {
    document.body.classList.remove("toggle");
    $("main").inert = false;
  }
}
