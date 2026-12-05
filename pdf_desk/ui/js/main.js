/** Start the page: fetch what the app remembers, wire the bars and the keyboard, and take in files. */

import { call, remember } from "./api.js";
import { PAGE_PARTS, columns, holding, initDesk, reveal, takeLanding } from "./desk.js";
import { openExport } from "./exporter.js";
import {
  $, KEY_ZOOM, WHEEL_ZOOM, askConfirm, busy, covered, icon, keyName, redoes, report, toast, undoes, zoomsIn,
} from "./parts.js";
import * as store from "./store.js";
import { openViewer } from "./viewer.js";

const { state } = store;
const zoom = /** @type {HTMLInputElement} */ ($("#zoom"));
const REMEMBER_AFTER = 400; // Milliseconds of rest before a slider's value is saved
// The pages' size before anything is remembered (the style sheet's --thumb): Ctrl+0 returns to it.
const USUAL_ZOOM = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--thumb"));
state.preferences.zoom = USUAL_ZOOM;

// --- Taking in files -------------------------------------------------------------------------------------------------

/** Ask for the password of a protected file. Resolves to the opened source, or null when the user leaves it out. */
function unlock(source) {
  const dialog = /** @type {HTMLDialogElement} */ ($("#unlock-dialog"));
  const input = /** @type {HTMLInputElement} */ ($("#unlock-password"));
  const error = $("#unlock-error");
  $("#unlock-lead").textContent = `「${source.name}」は、パスワードで保護されています。`;
  input.value = error.textContent = "";
  dialog.showModal();
  input.focus();
  return new Promise(resolve => {
    const finish = opened => {
      $("#unlock-form").removeEventListener("submit", submit);
      $("#unlock-skip").removeEventListener("click", skip);
      dialog.removeEventListener("cancel", skip);
      dialog.close();
      resolve(opened);
    };
    const skip = () => finish(null);
    const submit = async event => {
      event.preventDefault();
      try {
        finish((await call("unlock", { id: source.id, password: input.value })).source);
      } catch (failure) {
        error.textContent = failure.message;
        input.select();
      }
    };
    $("#unlock-form").addEventListener("submit", submit);
    $("#unlock-skip").addEventListener("click", skip);
    dialog.addEventListener("cancel", skip);
  });
}

/** Lay opened files on the desk (asking for passwords on the way), and say which files were left out. */
async function land({ sources = [], skipped = [] }, at) {
  const ready = [];
  for (const source of sources) {
    const opened = source.locked ? await unlock(source) : source;
    if (opened) ready.push(opened);
  }
  store.addSources(ready, at);
  if (ready.length && state.selected.size) reveal([...state.selected][0]);
  if (skipped.length) {
    const [first, ...rest] = skipped;
    const more = rest.length ? `（ほか ${rest.length} 件）` : "";
    toast(`「${first.name}」は載せられませんでした。${first.reason}${more}`);
  }
}

const add = () => busy(() => call("open")).then(land).catch(report);

/** Ask before the window closes with work on the desk (the app holds the window open meanwhile). */
async function askToClose() {
  // Another question is open: it is answered first, or its answer would also be taken as this one's.
  if ($("#confirm-dialog").open) {
    call("close", { sure: false }).catch(() => {});
    return;
  }
  const sure = await askConfirm({
    title: "PDF Desk を閉じますか？",
    lead: "机に並べたページは、書き出していません。閉じると、並べ直した順番や向きは残りません。",
    yes: "閉じる",
  });
  call("close", { sure }).catch(() => {});
}

window.desk = {
  // The app calls this after files were dropped on the window: only it knows their full paths.
  receive: result => land(result, takeLanding()).catch(report),
  askToClose,
};

// --- The bars --------------------------------------------------------------------------------------------------------

/**
 * Say what was just done, with a button that undoes it. The notice leaves at the next edit, which undoing would undo.
 */
function offerUndo(message) {
  const made = store.editCount();
  const leave = toast(message, { action: "元に戻す", onAction: store.undo });
  const watch = () => {
    if (store.editCount() === made) return;
    store.events.removeEventListener("change", watch);
    leave();
  };
  store.events.addEventListener("change", watch);
}

function removeChosen() {
  const count = state.selected.size;
  if (!count) return;
  store.remove(state.selected);
  offerUndo(`${count} ページを机から外しました`);
}

function clearDesk() {
  store.clear();
  offerUndo("机を空にしました");
}

function removeFile(source) {
  store.remove(new Set(store.keysOf(source.id)));
  offerUndo(`「${source.name}」を机から外しました`);
}

let listed = "";
/**
 * List the files on the desk: a click on one chooses its pages, the button beside it takes it off the desk.
 * The list is made again only when the files change, and the keyboard stays at the same row.
 */
function renderFiles() {
  const counts = new Map();
  for (const page of state.pages) counts.set(page.source, (counts.get(page.source) ?? 0) + 1);
  const listing = [...counts].join(";");
  if (listing === listed) return;
  listed = listing;
  const list = $("#file-list");
  const focused = [...list.children].findIndex(item => item.contains(document.activeElement));
  list.replaceChildren(...[...counts].map(([id, count]) => {
    const source = state.sources.get(id);
    const row = document.createElement("li");
    row.innerHTML = `<button class="item" title="このファイルのページを選ぶ">`
      + `<span class="src"></span><span class="dim"></span></button>`
      + `<button class="icon quiet" title="このファイルを机から外す">${icon("close")}</button>`;
    $(".src", row).textContent = source.name;
    $(".dim", row).textContent = `${count} ページ`;
    $(".item", row).addEventListener("click", () => {
      const keys = store.keysOf(id);
      store.select(keys, keys[0]);
      reveal(keys[0]);
    });
    $(".icon", row).addEventListener("click", () => removeFile(source));
    return row;
  }));
  if (!counts.size) $("#files").hidePopover();
  else if (focused >= 0) $(".item", list.children[Math.min(focused, list.children.length - 1)]).focus();
}

function openChosen() {
  const chosen = store.selectedPages();
  if (chosen.length === 1) openViewer(chosen[0].key); // As the button: only one chosen page can be opened.
}

function renderBars() {
  const pages = state.pages.length;
  const chosen = state.selected.size;
  for (const id of ["desk", "add", "zoom-control", "summary", "clear", "export"]) $(`#${id}`).hidden = !pages;
  $("#empty").hidden = Boolean(pages);
  $("#history").hidden = !pages && !store.canUndo(); // After the desk was emptied, undo can bring the pages back.
  $("#undo").disabled = !store.canUndo();
  $("#redo").disabled = !store.canRedo();
  $("#selection").hidden = !chosen;
  $("#selection-count").textContent = `${chosen} ページを選択中`;
  $("#open-page").disabled = chosen !== 1;
  const files = new Set(state.pages.map(page => page.source)).size;
  $("#summary").innerHTML = `<b>${files}</b><span>ファイル</span><b>${pages}</b><span>ページ</span>${icon("up")}`;
  renderFiles();
  guard();
}

let guarded = false;
/** Tell the app when closing the window would start to lose work, and when it would no longer. */
function guard() {
  if (store.unsaved() === guarded) return;
  guarded = !guarded;
  call("guard", { unsaved: guarded }).catch(() => {});
}

$("#add").addEventListener("click", add);
$("#choose").addEventListener("click", add);
$("#drop").addEventListener("click", add);
$("#undo").addEventListener("click", store.undo);
$("#redo").addEventListener("click", store.redo);
$("#turn-left").addEventListener("click", () => store.rotate(state.selected, -90));
$("#turn-right").addEventListener("click", () => store.rotate(state.selected, 90));
$("#open-page").addEventListener("click", openChosen);
$("#remove").addEventListener("click", removeChosen);
$("#clear").addEventListener("click", clearDesk);
$("#export").addEventListener("click", openExport);

/** Show the pages of the desk at a width (the slider's value). */
const showZoom = value => document.documentElement.style.setProperty("--thumb", `${value}px`);

let remembering;
function setZoom(value) {
  state.preferences.zoom = value;
  showZoom(value);
  clearTimeout(remembering);
  remembering = setTimeout(() => remember({ zoom: value }), REMEMBER_AFTER);
}
zoom.addEventListener("input", () => setZoom(Number(zoom.value)));

/** Set the pages' size from the wheel or a key: the slider follows, and keeps the value to its own range and steps. */
function zoomTo(value) {
  zoom.value = String(value);
  if (Number(zoom.value) !== state.preferences.zoom) setZoom(Number(zoom.value));
}

/** The size the wheel has reached: finer than the slider's steps, so that a slow pinch adds up. */
let wheeled = null;
document.addEventListener("wheel", event => {
  if (!event.ctrlKey) return;
  event.preventDefault(); // Ctrl with the wheel never scales the whole window, as it would in a browser.
  if (covered() || !state.pages.length) return; // An opened page has its own zoom (see viewer.js).
  if (wheeled === null || Math.abs(wheeled - state.preferences.zoom) > Number(zoom.step)) {
    wheeled = state.preferences.zoom;
  }
  wheeled = Math.max(Number(zoom.min), Math.min(Number(zoom.max), wheeled * Math.exp(-event.deltaY * WHEEL_ZOOM)));
  holding(event.clientX, event.clientY, () => zoomTo(wheeled));
}, { passive: false });

// A click on anything that is not a page or a control lets the chosen pages go.
document.addEventListener("click", event => {
  if (!state.selected.size || covered()) return;
  if (!event.target.closest(`${PAGE_PARTS}, button, input, label, dialog, [popover], .toast`)) store.select([]);
});

// --- The keyboard ----------------------------------------------------------------------------------------------------

/** Move the selection to the page before or after the one it rests on. */
function stepSelection(by, extend) {
  const keys = state.pages.map(page => page.key);
  if (!keys.length) return;
  // The anchor outlasts the selection; the keys step from it only while something is chosen.
  const from = keys.indexOf(state.focus ?? (state.selected.size ? state.anchor : null));
  // With nothing chosen, a step starts at the first page; End (an endless step) at the last.
  const to = from < 0 ? (by === Infinity ? keys.length - 1 : 0) : Math.max(0, Math.min(keys.length - 1, from + by));
  if (extend) store.selectTo(keys[to]);
  else store.select([keys[to]]);
  reveal(keys[to]);
}

document.addEventListener("keydown", event => {
  // A key the opened page has taken (Esc closes it) is not also the desk's.
  // While the list of files is open, the keys are its own (Esc closes it).
  if (event.defaultPrevented || covered() || $("#files").matches(":popover-open")) return;
  const key = keyName(event);
  // A text field keeps every key, the slider its arrows, and a button the Enter that presses it.
  const field = event.target.closest("input");
  if (field && (field.type !== "range" || key.startsWith("Arrow"))) return;
  if (key === "Enter" && event.target.closest("button")) return;
  const command = event.ctrlKey || event.metaKey;
  if (command && key === "o") add();
  else if (command && key === "a") store.selectAll();
  else if (command && undoes(event)) store.undo();
  else if (command && redoes(event)) store.redo();
  else if (command && (key === "s" || key === "e")) openExport();
  else if (command && zoomsIn(event)) zoomTo(state.preferences.zoom * KEY_ZOOM);
  else if (command && key === "-") zoomTo(state.preferences.zoom / KEY_ZOOM);
  else if (command && key === "0") zoomTo(USUAL_ZOOM);
  else if (command || event.altKey) return;
  else if (key === "Delete" || key === "Backspace") removeChosen();
  else if (key === "r") store.rotate(state.selected, event.shiftKey ? -90 : 90);
  else if (key === "Enter") openChosen();
  else if (key === "Escape") store.select([]);
  else if (key === "ArrowLeft") stepSelection(-1, event.shiftKey);
  else if (key === "ArrowRight") stepSelection(1, event.shiftKey);
  else if (key === "ArrowUp") stepSelection(-columns(), event.shiftKey);
  else if (key === "ArrowDown") stepSelection(columns(), event.shiftKey);
  else if (key === "Home") stepSelection(-Infinity, event.shiftKey);
  else if (key === "End") stepSelection(Infinity, event.shiftKey);
  else return;
  event.preventDefault();
});

// A native app has no web context menu; text fields keep theirs (paste).
document.addEventListener("contextmenu", event => { if (!event.target.closest("input")) event.preventDefault(); });

// --- The look: light or dark -----------------------------------------------------------------------------------------

const system = matchMedia("(prefers-color-scheme: dark)");
const isDark = () => state.preferences.theme === "system" ? system.matches : state.preferences.theme === "dark";

/** Show the page in the look that is set, and the button with the look it switches to. */
function showTheme() {
  if (!["light", "dark"].includes(state.preferences.theme)) state.preferences.theme = "system";
  document.documentElement.dataset.theme = state.preferences.theme;
  const button = $("#theme");
  button.innerHTML = icon(isDark() ? "sun" : "moon");
  button.title = isDark() ? "明るい見た目にする" : "暗い見た目にする";
  dressWindow();
}

/** Switch to the other look. The look Windows asks for is not kept as a choice: the app goes on following Windows. */
function switchTheme() {
  const dark = !isDark();
  const theme = state.preferences.theme = dark === system.matches ? "system" : dark ? "dark" : "light";
  showTheme();
  remember({ theme });
}
$("#theme").addEventListener("click", switchTheme);
system.addEventListener("change", showTheme);

/** Tell the app the page's colours, so the title bar and the border match (at every change of the look). */
function dressWindow() {
  const probe = document.createElement("i");
  document.body.append(probe);
  const hex = variable => {
    probe.style.color = `var(${variable})`;
    const [red, green, blue] = getComputedStyle(probe).color.match(/\d+/g).map(Number);
    return "#" + [red, green, blue].map(channel => channel.toString(16).padStart(2, "0")).join("");
  };
  call("theme", { caption: hex("--desk"), text: hex("--ink"), dark: isDark() }).catch(() => {});
  probe.remove();
}

/**
 * Remembered preferences without the choices their controls do not offer (from a damaged settings file): the defaults
 * keep their place, as the theme's does.
 * @param {unknown} values
 * @param {Record<string, string>} controls The selector of the one-of-several control of each choice
 */
function offered(values, controls) {
  if (typeof values !== "object" || values === null) return {};
  return Object.fromEntries(Object.entries(values).filter(([key, value]) => !(key in controls)
    || $(controls[key]).querySelector(`button[value="${CSS.escape(String(value))}"]`)));
}

// --- Start -----------------------------------------------------------------------------------------------------------

try {
  const boot = await call("state");
  const { export: exportOptions, ...rest } = boot.preferences ?? {};
  Object.assign(state.preferences, offered(rest, { cutFormat: "#cut-format" }));
  Object.assign(state.preferences.export,
    offered(exportOptions, { format: "#export-format", split: "#export-split", fit: "#export-fit" }));
  zoom.value = String(state.preferences.zoom);
  showZoom(state.preferences.zoom);
  showTheme();

  store.events.addEventListener("change", renderBars);
  initDesk({ open: openViewer });
  renderBars();
  await land(boot);
} catch (error) {
  showTheme(); // The page shows nothing until its look is set.
  report(error);
}
