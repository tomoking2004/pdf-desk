/**
 * Small parts shared by the screens: notices, the confirmation dialog, the one-of-several control, the pace of the
 * style sheet, and the shortcuts the desk and the opened page both take.
 */

import { ApiError, UNEXPECTED, call } from "./api.js";

/** @returns {HTMLElement} */
export const $ = (selector, root = document) => root.querySelector(selector);

/** The last part of a path. */
export const basename = path => path.split(/[\\/]/).pop();

/** A file name without its extension. */
export const stem = name => name.replace(/\.[^.]+$/, "");

/** The markup of an icon of index.html. */
export const icon = name => `<svg class="i"><use href="#i-${name}"/></svg>`;

/** Show the "working" pointer while the app is busy. Returns what the work returns. */
export async function busy(work) {
  document.body.classList.add("busy");
  try {
    return await work();
  } finally {
    document.body.classList.remove("busy");
  }
}

let pace;
/** The style sheet's slower pace (--slow, --ease) as the options of an animation: read once, at the first use. */
export function slowPace() {
  if (!pace) {
    const root = getComputedStyle(document.documentElement);
    pace = {
      duration: parseFloat(root.getPropertyValue("--slow")) * 1000, easing: root.getPropertyValue("--ease").trim(),
    };
  }
  return pace;
}

// --- Notices ---------------------------------------------------------------------------------------------------------

const TOAST_TIME = 6000; // Milliseconds a notice stays
const TOAST_TIME_WITH_ACTION = 10000; // Milliseconds a notice with a button stays

/**
 * Tell the user something in one sentence, in the foot of the window (the same place on every screen).
 * It takes the place of the notice before it, and leaves by itself.
 * @param {string} message
 * @param {{action?: string, onAction?: () => void}} [options]
 *   A button that answers the notice ("undo", "open the folder")
 * @returns {() => void} Call it to take the notice away early
 */
export function toast(message, { action, onAction } = {}) {
  const host = $("#toasts");
  const element = document.createElement("div");
  element.className = "toast";
  element.innerHTML = `<p></p>${action ? `<button class="act"></button>` : ""}`
    + `<button class="shut" title="閉じる">${icon("close")}</button>`;
  $("p", element).textContent = $("p", element).title = message; // The tooltip has the whole of a clipped sentence.
  const leave = () => {
    if (!element.isConnected) return;
    element.classList.add("leaving");
    setTimeout(() => element.remove(), slowPace().duration); // As long as its transition
  };
  if (action) {
    $(".act", element).textContent = action;
    $(".act", element).addEventListener("click", () => { leave(); onAction(); });
  }
  $(".shut", element).addEventListener("click", leave);
  host.replaceChildren(element);
  setTimeout(leave, action ? TOAST_TIME_WITH_ACTION : TOAST_TIME);
  return leave;
}

/** Say that a file was written, with a button that shows it in its folder. */
export function toastWritten(message, path) {
  toast(message, { action: "フォルダを開く", onAction: () => call("reveal", { path }).catch(report) });
}

/** Show a failure as a notice: its own sentence when it has one. */
export function report(error) {
  console.error(error);
  toast(error instanceof ApiError ? error.message : UNEXPECTED);
}

// --- Dialogs ---------------------------------------------------------------------------------------------------------

/**
 * Ask a yes-or-no question. The cautious answer is the default button.
 * @param {{title: string, lead?: string, yes: string, no?: string}} question
 * @returns {Promise<boolean>}
 */
export function askConfirm({ title, lead = "", yes, no = "キャンセル" }) {
  const dialog = /** @type {HTMLDialogElement} */ ($("#confirm-dialog"));
  $("#confirm-title").textContent = title;
  $("#confirm-lead").textContent = lead;
  $("#confirm-lead").hidden = !lead;
  $("#confirm-yes").textContent = yes;
  $("#confirm-no").textContent = no;
  dialog.returnValue = "no";
  dialog.showModal();
  $("#confirm-no").focus();
  return new Promise(resolve => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "yes"), { once: true });
  });
}

/** Whether a dialog is open (the shortcuts of what lies under it are then off). */
export const dialogOpen = () => Boolean(document.querySelector("dialog[open]"));

/** Whether a dialog or the opened page covers the desk (its shortcuts are then off). */
export const covered = () => dialogOpen() || !$("#view").hidden;

/**
 * Make a row of buttons a one-of-several control. Tab stops once, on the chosen button; the arrow keys choose another.
 * @param {HTMLElement} element The .seg element, whose buttons carry the values
 * @param {(value: string) => void} [onChange]
 */
export function segmented(element, onChange) {
  const buttons = [...element.querySelectorAll("button")];
  const control = {
    get value() { return buttons.find(button => button.ariaChecked === "true")?.value; },
    set value(value) {
      for (const button of buttons) {
        button.ariaChecked = String(button.value === value);
        button.tabIndex = button.value === value ? 0 : -1;
      }
    },
    /** @returns {HTMLButtonElement} */ button: value => buttons.find(button => button.value === value),
  };
  const choose = button => {
    if (button.disabled || button.ariaChecked === "true") return;
    control.value = button.value;
    onChange?.(button.value);
  };
  element.addEventListener("click", event => {
    const button = event.target.closest("button");
    if (button) choose(button);
  });
  element.addEventListener("keydown", event => {
    const by = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[event.key];
    if (!by) return;
    event.preventDefault(); // Neither the desk nor the opened page takes these arrows.
    const open = buttons.filter(button => !button.disabled);
    const next = open[(open.indexOf(event.target.closest("button")) + by + open.length) % open.length];
    choose(next);
    next.focus();
  });
  return control;
}

// --- Shortcuts -------------------------------------------------------------------------------------------------------

export const WHEEL_ZOOM = 0.002; // How much a pixel of the wheel zooms: a notch of a mouse wheel is about a quarter
export const KEY_ZOOM = 1.25; // How much a press of Ctrl with + or - zooms

/** The key pressed, as the shortcuts name it: a character in lower case, or the key's name ("Enter"). */
export const keyName = event => event.key.length === 1 ? event.key.toLowerCase() : event.key;

/** Whether the key zooms in with Ctrl. + is on ; on a Japanese keyboard. */
export const zoomsIn = event => ["+", "=", ";"].includes(keyName(event));

/** Whether the key undoes with Ctrl (Z), or redoes (Y, or Shift+Z). */
export const undoes = event => keyName(event) === "z" && !event.shiftKey;
export const redoes = event => keyName(event) === "y" || (keyName(event) === "z" && event.shiftKey);
