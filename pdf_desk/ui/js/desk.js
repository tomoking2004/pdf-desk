/** The desk: every page as a small sheet, in the order they will be written. Click to choose, drag to reorder. */

import { pageImage } from "./api.js";
import { $, slowPace } from "./parts.js";
import { aspect, chosenByHand, events, move, select, selectTo, sideways, state, toggle } from "./store.js";

const desk = $("#desk");
const marker = $("#marker");
const MOVE_TYPE = "application/x-pdf-desk-pages"; // Marks a drag that started on the desk itself
const SHARP = 360; // Pictures are asked for at this width, or twice it when the sheets are shown larger
const NEAR = "150%"; // Pages within this much of the desk's height above and below it keep their pictures
const SETTLE = 120; // Milliseconds a page must stay near before its picture is asked for

/** @type {Map<string, HTMLElement>} The element of each page on the desk, by the page's key */
const elements = new Map();
/** @type {(key: string) => void} */
let onOpen = () => {};
/** Where files being dropped will land (the app tells the page what they were a moment later). */
let landing = null;

/** Take the position the last drop of files pointed at (once). */
export function takeLanding() {
  const position = landing;
  landing = null;
  return position ?? undefined;
}

// --- Pictures: only of the pages near the part of the desk in view ---------------------------------------------------
// A desk of a thousand pages must not render and hold a thousand pictures. A page gets its picture when it has stayed
// near the view for a moment (pages flown past while scrolling never ask), and gives it up when it is far again.

/** @type {Set<HTMLElement>} The pages near the view */
const near = new Set();
let settling;

function loadNear() {
  for (const figure of near) {
    const image = $("img", figure);
    if (image.getAttribute("src") !== figure.dataset.picture) image.src = figure.dataset.picture;
  }
}

const watcher = new IntersectionObserver(entries => {
  for (const { target, isIntersecting } of entries) {
    if (isIntersecting) near.add(target);
    else {
      near.delete(target);
      $("img", target).removeAttribute("src"); // Also drops a request not yet answered.
    }
  }
  clearTimeout(settling);
  settling = setTimeout(loadNear, SETTLE);
}, { root: desk, rootMargin: `${NEAR} 0px` });

function create(page) {
  const source = state.sources.get(page.source);
  const figure = document.createElement("figure");
  figure.className = "page";
  figure.draggable = true;
  figure.dataset.key = page.key;
  figure.innerHTML = `<div class="slot"><div class="sheet"><img alt="" decoding="async" draggable="false"></div></div>
    <figcaption class="cap"><span class="n"></span><span class="src"></span></figcaption>`;
  $(".src", figure).textContent = source.name;
  $(".sheet", figure).title = $(".cap", figure).title = `${source.name}（${page.index + 1} ページ目）`;
  watcher.observe(figure);
  return figure;
}

/** @type {Map<string, number>} The rotation each page on the desk is shown at, by the page's key */
const shownRotations = new Map();
const still = matchMedia("(prefers-reduced-motion: reduce)");

/**
 * Show a turn. The sheet has its new shape and its picture the new direction already; turned back by the difference
 * it looks as it did before, and from there it swings into place as one piece of paper.
 */
function swing(sheet, from) {
  if (!still.matches) sheet.animate([{ rotate: `${from}deg` }, { rotate: "0deg" }], slowPace());
}

/** Bring the elements in line with the state: the same pages, in the same order, chosen or not, turned or not. */
function render() {
  const width = state.preferences.zoom * devicePixelRatio > SHARP ? SHARP * 2 : SHARP;
  let previous = marker;
  state.pages.forEach((page, position) => {
    let figure = elements.get(page.key);
    if (!figure) elements.set(page.key, figure = create(page));
    if (previous.nextElementSibling !== figure) previous.after(figure);
    previous = figure;

    figure.classList.toggle("on", state.selected.has(page.key));
    $(".n", figure).textContent = position + 1;
    const sheet = $(".sheet", figure);
    const before = shownRotations.get(page.key);
    shownRotations.set(page.key, page.rotation);
    if (before !== undefined && before !== page.rotation) swing(sheet, before - page.rotation);
    sheet.style.setProperty("--a", aspect(page));
    sheet.style.setProperty("--r", `${page.rotation}deg`);
    sheet.classList.toggle("sideways", sideways(page));
    figure.dataset.picture = pageImage(page.source, page.index, width);
  });
  const live = new Set(state.pages.map(page => page.key));
  for (const [key, figure] of elements) {
    if (!live.has(key)) {
      watcher.unobserve(figure);
      near.delete(figure);
      figure.remove();
      elements.delete(key);
      shownRotations.delete(key);
    }
  }
  loadNear(); // A page already shown follows a change of sharpness at once.
}

// --- Choosing --------------------------------------------------------------------------------------------------------

/** What stands for a page under the pointer: its sheet and its name, not the room around the sheet. */
export const PAGE_PARTS = ".page .sheet, .page .cap";
const keyOf = event => event.target.closest?.(PAGE_PARTS)?.closest(".page").dataset.key;

// A click chooses the page alone, whatever was chosen before; with Ctrl it adds the page or takes it out. A click on
// the one page chosen lets it go. (A click beside the pages lets them all go: see main.js.)
desk.addEventListener("click", event => {
  const key = keyOf(event);
  if (!key || event.detail > 1) return; // The second click of a double click opens the page (below).
  if (event.shiftKey) selectTo(key);
  else if (event.ctrlKey) toggle(key);
  else if (state.selected.size === 1 && state.selected.has(key) && chosenByHand()) select([]);
  else select([key]);
});

desk.addEventListener("dblclick", event => {
  const key = keyOf(event);
  if (key) onOpen(key); // The clicks chose it already.
});

// --- Dragging: pages to another place, or files from outside ---------------------------------------------------------

/**
 * Find where a pointer points between the pages.
 * @returns {{position: number, beside: HTMLElement|undefined, after: boolean}}
 *   The position in the order, and the page the marker is drawn beside (before it, or after it).
 */
function between(x, y) {
  const figures = state.pages.map(page => elements.get(page.key));
  for (const [position, figure] of figures.entries()) {
    const box = figure.getBoundingClientRect();
    if (y < box.top) { // Past the end of the row above: after its last page
      return position
        ? { position, beside: figures[position - 1], after: true }
        : { position, beside: figure, after: false };
    }
    if (y <= box.bottom && x < box.left + box.width / 2) return { position, beside: figure, after: false };
  }
  return { position: figures.length, beside: figures.at(-1), after: true };
}

function showMarker({ beside, after }) {
  if (!beside) return;
  const box = beside.getBoundingClientRect();
  const ground = desk.getBoundingClientRect();
  const gap = parseFloat(getComputedStyle(desk).columnGap) / 2;
  marker.style.left = `${(after ? box.right + gap : box.left - gap) - ground.left + desk.scrollLeft}px`;
  marker.style.top = `${box.top - ground.top + desk.scrollTop}px`;
  marker.style.height = `${box.height}px`;
  marker.hidden = false;
}

function endDrag() {
  marker.hidden = true;
  document.body.classList.remove("dropping");
  for (const figure of elements.values()) figure.classList.remove("dragged");
}

// A drag starts on the whole page (the element that is dragged), so where it was pressed tells whether it was on the
// sheet or its name, or on the room around them.
let pressed = null;
desk.addEventListener("pointerdown", event => { pressed = event.target; });

desk.addEventListener("dragstart", event => {
  const key = keyOf({ target: pressed });
  if (!key) {
    event.preventDefault(); // The room around a sheet is the desk's, and the desk does not move.
    return;
  }
  // The chosen pages move together when the user chose them, and chose some of the desk: pages chosen only to show
  // where they landed do not follow, and the whole desk has nowhere to move. Otherwise the dragged page moves alone.
  const together = state.selected.has(key) && chosenByHand() && state.selected.size < state.pages.length;
  if (!together) select([key]);
  event.dataTransfer.setData(MOVE_TYPE, "");
  event.dataTransfer.effectAllowed = "move";
  // After the browser has taken its picture of the dragged page, fade every page that moves with it.
  requestAnimationFrame(() => { for (const chosen of state.selected) elements.get(chosen)?.classList.add("dragged"); });
});
desk.addEventListener("dragend", endDrag);

const kindOf = event => event.dataTransfer.types.includes(MOVE_TYPE) ? "pages"
  : event.dataTransfer.types.includes("Files") ? "files" : null;

document.addEventListener("dragover", event => {
  const kind = kindOf(event);
  if (!kind) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = kind === "pages" ? "move" : "copy";
  if (kind === "files") document.body.classList.add("dropping");
  if (state.pages.length) showMarker(between(event.clientX, event.clientY));
});

document.addEventListener("dragleave", event => {
  if (!event.relatedTarget) endDrag(); // The pointer left the window.
});

document.addEventListener("drop", event => {
  const kind = kindOf(event);
  if (!kind) return;
  event.preventDefault();
  const { position } = between(event.clientX, event.clientY);
  if (kind === "pages") move(state.selected, position);
  else landing = state.pages.length ? position : null;
  endDrag();
});

/** Scroll a page into view (after the keyboard moved the selection to it, or files landed). */
export const reveal = key => elements.get(key)?.scrollIntoView({ block: "nearest", behavior: "smooth" });

/** How many pages lie in a row of the desk. */
export function columns() {
  const figures = state.pages.map(page => elements.get(page.key)).filter(Boolean);
  const beyond = figures.findIndex(figure => figure.offsetTop !== figures[0].offsetTop);
  return beyond < 0 ? figures.length : beyond;
}

/** Change the desk in a way that moves its pages (their size), keeping the page under a point where it is. */
export function holding(clientX, clientY, change) {
  const held = document.elementFromPoint(clientX, clientY)?.closest(".page");
  const before = held?.getBoundingClientRect();
  change();
  if (!held) return;
  // The same part of the page stays under the pointer, as far as the rows allow.
  const after = held.getBoundingClientRect();
  desk.scrollTop += after.top + (clientY - before.top) / before.height * after.height - clientY;
}

/**
 * Start showing the desk.
 * @param {{open: (key: string) => void}} handlers `open` is called to open a page large
 */
export function initDesk({ open }) {
  onOpen = open;
  events.addEventListener("change", render);
  render();
}
