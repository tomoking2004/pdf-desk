/**
 * One page, opened large. A region of it is cut out as SVG, PNG, JPG or PDF: the region is drawn by dragging,
 * or taken from a figure the app found on the page by a click on it.
 */

import { call, pageImage, remember } from "./api.js";
import {
  $, KEY_ZOOM, WHEEL_ZOOM, basename, busy, dialogOpen, keyName, redoes, report, segmented, stem, toastWritten, undoes,
  zoomsIn,
} from "./parts.js";
import { aspect, events, quarter, reference, rotate, sideways, state } from "./store.js";

const view = $("#view");
const stage = $("#stage");
const sheet = $("#view-sheet");
const image = $("#view-image");
const figuresElement = $("#figures");
const veil = $("#veil");
const hole = $("#hole");
const regionElement = $("#region");
const pan = $("#pan");
const zoomInput = /** @type {HTMLInputElement} */ ($("#view-zoom"));
const MAX_WIDTH = 2400; // Pixels of the picture asked for
const SHARP_WIDTH = 4096; // Pixels of the picture asked for once the page is shown larger (the widest the app draws)
const MAX_ZOOM = Number(zoomInput.max) / 100; // Times the size at which the page fills the stage (the slider's end)
const PICTURE_STEP = 200; // Pixels by which the width of a picture asked for grows, so that few widths are asked for
const SHARPEN_AFTER = 200; // Milliseconds of rest before the sharper picture is asked for
const CREEP_EDGE = 32; // Pixels from an edge of the pan within which a drag scrolls a page shown larger
const CREEP = 0.35; // Pixels scrolled in a frame for each pixel the pointer is past that line
const CREEP_MAX = 28; // The most pixels scrolled in a frame
const SLIP = 6; // A region narrower than this many pixels is a slip of the hand.
const BAR_ROOM = 64; // Height the bar under a region needs
const HINT = {
  drag: "ページの上をドラッグして、切り出す範囲を囲みます",
  figures: "図をクリックするか、ドラッグして範囲を囲みます",
};

/** @typedef {{x0: number, y0: number, x1: number, y1: number}} Box As fractions of the displayed page */

/** @type {string|null} The key of the page shown */
let current = null;
/** The rotation the page shown is drawn at */
let turned = 0;
/**
 * The turns made on each page while the view is open, by the page's key: the rotations to go back to, and forth.
 * Undo and redo here are the page's own: they go back over these turns only, never over the desk's edits.
 * @type {Map<string, {back: number[], forth: number[]}>}
 */
const turns = new Map();
const turnsOf = key => turns.get(key) ?? turns.set(key, { back: [], forth: [] }).get(key);
/** @type {Box|null} The region to cut */
let region = null;
/** @type {Box[]} The figures found on the page shown */
let figures = [];
/** How large the page is shown: 1 fills the stage. */
let zoom = 1;
/** The picture shown: how wide it is, and how wide a picture of this page may be asked for. */
let picture = { width: 0, limit: 0 };
let sharpening;

const format = segmented($("#cut-format"), value => {
  state.preferences.cutFormat = value;
  remember({ cutFormat: value });
});

const position = () => state.pages.findIndex(page => page.key === current);
const shownPage = () => state.pages[position()];
const clamp = value => Math.max(0, Math.min(1, value));
const place = ({ x0, y0, x1, y1 }) => ({
  left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` });

/** Size the sheet to fill the stage at the page's proportions, times the zoom. */
function layout() {
  const page = shownPage();
  if (!page) return;
  // The room is measured on the stage, not on the pan: the pan's scroll bars come and go with the zoom.
  const style = getComputedStyle(pan);
  const room = {
    width: stage.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight),
    height: stage.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom),
  };
  const ratio = aspect(page);
  const width = Math.max(1, Math.min(room.width, room.height * ratio)) * zoom;
  sheet.style.setProperty("--w", `${width}px`);
  sheet.style.setProperty("--h", `${width / ratio}px`);
  drawRegion();
}

/** Show the page larger or smaller; the point of the page under `at` (the middle of the stage by default) stays put. */
function setZoom(value, at) {
  const next = Math.max(1, Math.min(MAX_ZOOM, value));
  if (next === zoom) return;
  const before = sheet.getBoundingClientRect();
  const ground = stage.getBoundingClientRect();
  const middle = { clientX: ground.left + ground.width / 2, clientY: ground.top + ground.height / 2 };
  const { clientX, clientY } = at ?? middle;
  const held = { x: (clientX - before.left) / before.width, y: (clientY - before.top) / before.height };
  zoom = next;
  zoomInput.value = String(Math.round(zoom * 100));
  pan.classList.toggle("zoomed", zoom > 1);
  layout();
  const after = sheet.getBoundingClientRect();
  pan.scrollLeft += after.left + held.x * after.width - clientX;
  pan.scrollTop += after.top + held.y * after.height - clientY;
  drawRegion();
  clearTimeout(sharpening);
  sharpening = setTimeout(sharpen, SHARPEN_AFTER);
}

/** Once the page is shown larger, swap its picture for one sharp enough for the largest zoom (once per page). */
function sharpen() {
  const page = shownPage();
  if (!page || zoom === 1) return;
  const key = current;
  const shown = (sideways(page) ? sheet.offsetHeight : sheet.offsetWidth) / zoom;
  const wanted = Math.min(picture.limit, Math.ceil(shown * MAX_ZOOM * devicePixelRatio / PICTURE_STEP) * PICTURE_STEP);
  if (wanted <= picture.width) return;
  picture.width = wanted;
  const address = pageImage(page.source, page.index, wanted);
  const sharper = new Image();
  sharper.onload = () => { if (current === key) image.src = address; }; // The picture shown stays until this one is in.
  sharper.src = address;
}

function show(key) {
  current = key;
  const index = position();
  const page = state.pages[index];
  const source = state.sources.get(page.source);
  const { width, height } = source.pages[page.index];
  const onSide = sideways(page);
  $("#view-name").textContent = source.name;
  $("#view-position").textContent = `${page.index + 1} ページ目`;
  showSteps(index);
  showTurns();
  turned = page.rotation;
  sheet.classList.toggle("sideways", onSide);
  sheet.style.setProperty("--r", `${quarter(page)}deg`);
  // The picture is asked for once, wide enough for a maximized window on this screen.
  const longest = Math.max(screen.width, screen.height) * devicePixelRatio;
  const narrow = onSide ? 1 : Math.min(1, width / height);
  const wanted = Math.min(MAX_WIDTH, Math.ceil(longest * narrow / PICTURE_STEP) * PICTURE_STEP);
  image.src = pageImage(page.source, page.index, wanted);
  picture = { width: wanted, limit: Math.max(wanted, Math.floor(SHARP_WIDTH * narrow)) };
  // Every page opens filling the stage.
  clearTimeout(sharpening);
  zoom = 1;
  zoomInput.value = "100";
  pan.classList.remove("zoomed");
  region = null;
  drawFigures([]);
  layout();
  // Finding the figures of a page full of drawings takes a moment: the page is shown first.
  call("figures", { page: reference(page) })
    .then(answer => { if (current === key) drawFigures(answer.figures); })
    .catch(() => {}); // Without them, a region is still drawn by hand.
}

/** Show the buttons to the previous and the next page where there is one. */
function showSteps(index = position()) {
  $("#view-previous").hidden = index === 0;
  $("#view-next").hidden = index === state.pages.length - 1;
}

/** Let the page's undo and redo be pressed when there is a turn to go back or forth over. */
function showTurns() {
  const { back, forth } = turnsOf(current);
  $("#view-undo").disabled = !back.length;
  $("#view-redo").disabled = !forth.length;
}

/** Outline the figures found on the page; each takes a click (see the pointer handling below). */
function drawFigures(boxes) {
  figures = boxes.map(([x0, y0, x1, y1]) => ({ x0, y0, x1, y1 }));
  figuresElement.replaceChildren(...figures.map((box, number) => {
    const outline = document.createElement("i");
    outline.dataset.figure = String(number);
    Object.assign(outline.style, place(box));
    return outline;
  }));
  $("#view-hint").textContent = figures.length ? HINT.figures : HINT.drag;
}

function drawRegion() {
  const drawn = Boolean(region);
  regionElement.hidden = veil.hidden = !drawn;
  $("#view-hint").hidden = drawn;
  if (!drawn) return;
  Object.assign(regionElement.style, place(region));
  Object.assign(hole.style, place(region));
  // Near the bottom of the stage there is no room under the region: the bar goes above it.
  const below = stage.getBoundingClientRect().bottom - sheet.getBoundingClientRect().top
    - region.y1 * sheet.offsetHeight;
  regionElement.classList.toggle("low", below < BAR_ROOM);
}

function setRegion(box) {
  region = box;
  drawRegion();
}

// --- Drawing, moving and resizing the region -------------------------------------------------------------------------

// A region may start anywhere that is not a control (beside the page, on the bar above it, on the foot below it)
// and end anywhere: what is kept of it is the part on the page.
document.addEventListener("pointerdown", event => {
  if (view.hidden || event.button !== 0 || event.target.closest("button, .zoom, .cutbar, .toast, dialog")) return;
  const ground = pan.getBoundingClientRect();
  // The pan's scroll bars keep their own presses.
  const onScrollBar = event.clientX >= ground.left + pan.clientWidth || event.clientY >= ground.top + pan.clientHeight;
  if (event.target === pan && onScrollBar) return;
  event.preventDefault();
  // The sheet is measured at every move: a zoomed page may be scrolled while the region is drawn.
  const at = pointer => {
    const box = sheet.getBoundingClientRect();
    return { x: clamp((pointer.clientX - box.left) / box.width), y: clamp((pointer.clientY - box.top) / box.height) };
  };
  const start = at(event);
  const handle = event.target.dataset?.handle;
  const moving = !handle && event.target === regionElement;
  const figure = figures[event.target.dataset?.figure];
  const before = region && { ...region };
  // A corner is dragged against the opposite corner; a new region against the point where it started.
  const fixed = handle
    ? { x: handle.includes("w") ? before.x1 : before.x0, y: handle.includes("n") ? before.y1 : before.y0 }
    : start;
  let dragged = false;
  let last = event;
  let creeping;

  const drag = pointer => {
    last = pointer;
    const now = at(pointer);
    dragged = true;
    if (moving) {
      const dx = Math.max(-before.x0, Math.min(1 - before.x1, now.x - start.x));
      const dy = Math.max(-before.y0, Math.min(1 - before.y1, now.y - start.y));
      region = { x0: before.x0 + dx, y0: before.y0 + dy, x1: before.x1 + dx, y1: before.y1 + dy };
    } else {
      region = {
        x0: Math.min(fixed.x, now.x), y0: Math.min(fixed.y, now.y),
        x1: Math.max(fixed.x, now.x), y1: Math.max(fixed.y, now.y),
      };
    }
    regionElement.classList.add("drawing");
    drawRegion();
  };
  // A page shown larger is scrolled while the pointer is held at an edge of the pan, or beyond it.
  const creep = () => {
    const box = pan.getBoundingClientRect();
    const push = (value, low, high) => Math.max(-CREEP_MAX, Math.min(CREEP_MAX,
      (Math.min(0, value - low - CREEP_EDGE) + Math.max(0, value - high + CREEP_EDGE)) * CREEP));
    const left = pan.scrollLeft;
    const top = pan.scrollTop;
    if (dragged) {
      pan.scrollBy(push(last.clientX, box.left, box.left + pan.clientWidth),
        push(last.clientY, box.top, box.top + pan.clientHeight));
    }
    if (pan.scrollLeft !== left || pan.scrollTop !== top) drag(last);
    creeping = requestAnimationFrame(creep);
  };
  if (zoom > 1) creeping = requestAnimationFrame(creep);
  const drop = () => {
    cancelAnimationFrame(creeping);
    pan.removeEventListener("pointermove", drag);
    pan.removeEventListener("pointerup", drop);
    pan.removeEventListener("pointercancel", drop);
    regionElement.classList.remove("drawing");
    const box = sheet.getBoundingClientRect();
    const slip = region && ((region.x1 - region.x0) * box.width < SLIP || (region.y1 - region.y0) * box.height < SLIP);
    // A click, not a drag: on a figure it takes the figure; beside the region it lets the region go.
    if (!dragged && !moving && !handle) region = figure ? { ...figure } : null;
    else if (slip) region = before && (moving || handle) ? before : null;
    drawRegion();
  };
  pan.setPointerCapture(event.pointerId);
  pan.addEventListener("pointermove", drag);
  pan.addEventListener("pointerup", drop);
  pan.addEventListener("pointercancel", drop);
});

// --- Showing the page larger: the slider, Ctrl with the wheel (or a pinch), Ctrl with + - 0 --------------------------

zoomInput.addEventListener("input", () => setZoom(Number(zoomInput.value) / 100));
document.addEventListener("wheel", event => {
  // Without Ctrl, the wheel scrolls a page shown larger.
  if (view.hidden || !event.ctrlKey || dialogOpen()) return;
  event.preventDefault();
  setZoom(zoom * Math.exp(-event.deltaY * WHEEL_ZOOM), event);
}, { passive: false });
// Where the bar of the region has room changes as the page is scrolled.
pan.addEventListener("scroll", () => region && drawRegion());

async function cut() {
  const page = shownPage();
  const source = state.sources.get(page.source);
  try {
    const answer = await busy(() => call("cutout", {
      page: reference(page),
      box: [region.x0, region.y0, region.x1, region.y1],
      format: format.value,
      name: `${stem(source.name)}_p${page.index + 1}`,
    }));
    if (answer.cancelled) return;
    toastWritten(`「${basename(answer.files[0])}」に切り出しました`, answer.files[0]);
  } catch (error) {
    report(error);
  }
}

// --- Opening, closing, moving between pages --------------------------------------------------------------------------

/** What lies under the opened page: out of reach of the mouse and of Tab while it is open. */
const beneath = () => [$("body > .bar"), $("#desk"), $("#empty"), $("#files")];
/** @type {Element|null} Where the keyboard was before the page was opened: it goes back there. */
let returnTo = null;

/** Open a page of the desk large. */
export function openViewer(key) {
  format.value = state.preferences.cutFormat;
  turns.clear();
  returnTo = document.activeElement;
  for (const element of beneath()) element.inert = true;
  view.hidden = false;
  view.focus();
  show(key);
}

function close() {
  view.hidden = true;
  current = null;
  image.removeAttribute("src");
  for (const element of beneath()) element.inert = false;
  const back = returnTo?.isConnected && returnTo !== document.body ? returnTo : $("#desk");
  /** @type {HTMLElement} */ (back).focus({ preventScroll: true });
}

/** Turn the page shown, on the desk too. */
function turn(degrees) {
  const { back, forth } = turnsOf(current);
  back.push(shownPage().rotation);
  forth.length = 0;
  rotate(new Set([current]), degrees);
}

/** Go back over the last turn of the page shown (`from` and `to` are its lists of rotations), or forth again. */
function turnAgain(from, to) {
  const rotation = from.pop();
  if (rotation === undefined) return;
  to.push(shownPage().rotation);
  rotate(new Set([current]), rotation - shownPage().rotation);
}
const undoTurn = () => turnAgain(turnsOf(current).back, turnsOf(current).forth);
const redoTurn = () => turnAgain(turnsOf(current).forth, turnsOf(current).back);

function step(by) {
  const next = state.pages[position() + by];
  if (next) show(next.key);
}

$("#view-back").addEventListener("click", close);
$("#view-previous").addEventListener("click", () => step(-1));
$("#view-next").addEventListener("click", () => step(1));
$("#cut").addEventListener("click", cut);
$("#view-turn-left").addEventListener("click", () => turn(-90));
$("#view-turn-right").addEventListener("click", () => turn(90));
$("#view-undo").addEventListener("click", undoTurn);
$("#view-redo").addEventListener("click", redoTurn);
new ResizeObserver(() => current && layout()).observe(stage);

// The desk changes under an open page when the page is turned.
events.addEventListener("change", () => {
  if (view.hidden) return;
  const page = shownPage();
  if (!page) close();
  else if (page.rotation !== turned) show(current);
  else showSteps();
});

document.addEventListener("keydown", event => {
  if (view.hidden || event.defaultPrevented || dialogOpen()) return;
  const key = keyName(event);
  const command = event.ctrlKey || event.metaKey;
  if (command && zoomsIn(event)) setZoom(zoom * KEY_ZOOM);
  else if (command && key === "-") setZoom(zoom / KEY_ZOOM);
  else if (command && key === "0") setZoom(1);
  else if (command && undoes(event)) undoTurn();
  else if (command && redoes(event)) redoTurn();
  else if (command || event.altKey) return;
  else if (key === "r") turn(event.shiftKey ? -90 : 90);
  else if (key === "Escape") {
    if (region) setRegion(null); else close();
  } else if (event.target === zoomInput && key.startsWith("Arrow")) return; // The slider keeps its arrows.
  else if (key === "ArrowLeft") step(-1);
  else if (key === "ArrowRight") step(1);
  else if (key === "Enter" && region && !event.target.closest("button")) cut(); // A focused button takes its own Enter.
  else return;
  event.preventDefault();
});
