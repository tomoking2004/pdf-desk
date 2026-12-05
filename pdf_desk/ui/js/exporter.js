/** The "write out" dialog: what form, which pages, split or not, protected or not. Then the app asks where. */

import { ApiError, call, remember } from "./api.js";
import { $, askConfirm, basename, busy, icon, report, segmented, stem, toastWritten } from "./parts.js";
import { chosenByHand, markWritten, reference, selectedPages, state } from "./store.js";

const dialog = /** @type {HTMLDialogElement} */ ($("#export-dialog"));
const splitValue = /** @type {HTMLInputElement} */ ($("#export-split-value"));
const password = /** @type {HTMLInputElement} */ ($("#export-password"));
const numbers = /** @type {HTMLInputElement} */ ($("#export-numbers"));
const peek = $("#export-peek");
const lock = $("#export-lock");
const go = /** @type {HTMLButtonElement} */ ($("#export-go"));
const CONFLICTS_LISTED = 5; // Files named in the question about replacing them; the rest are counted

const format = segmented($("#export-format"), refresh);
const scope = segmented($("#export-scope"), value => { refresh(); if (value === "numbers") numbers.focus(); });
const split = segmented($("#export-split"), () => { refresh(); splitValue.select(); });
const fit = segmented($("#export-fit"));

/** Say a line at the foot of the dialog: what will happen, or (as a failure) what went wrong. */
function say(message, failure = false) {
  $("#export-hint").textContent = message;
  $("#export-hint").classList.toggle("error", failure);
}

/**
 * Read page numbers as typed: "1-3, 5, 8-" is pages 1 to 3, page 5, and page 8 to the last, in that order.
 * The numbers are the ones under the pages of the desk.
 * @returns {import("./store.js").Page[]|null} The pages, each once; null when the text cannot be read that way
 */
function numbered(text) {
  const last = state.pages.length;
  const positions = new Set();
  for (const part of text.normalize("NFKC").split(/[\s,、]+/).filter(Boolean)) {
    const range = part.match(/^(\d*)(?:([-~〜ー―‐]+)(\d*))?$/);
    if (!range || (!range[1] && !range[3])) return null;
    const from = range[1] ? Number(range[1]) : 1;
    const to = range[2] ? (range[3] ? Number(range[3]) : last) : from;
    if (from < 1 || to > last || from > to) return null;
    for (let position = from; position <= to; position++) positions.add(position);
  }
  return positions.size ? [...positions].map(position => state.pages[position - 1]) : null;
}

/** The pages the dialog is about to write (null when the numbers typed cannot be read). */
const chosen = () => scope.value === "selected" ? selectedPages()
  : scope.value === "numbers" ? numbered(numbers.value) : state.pages;

/** Show the password as dots or as text; the eye says which a click will do. */
function showPassword(shown) {
  password.type = shown ? "text" : "password";
  peek.innerHTML = icon(shown ? "eye-off" : "eye");
  peek.title = shown ? "パスワードを隠す" : "パスワードを表示する";
}

/** Show the rows that apply to what is chosen, and say in a line what will happen. */
function refresh() {
  const options = state.preferences.export;
  const pdf = format.value === "pdf";
  const pages = chosen() ?? [];
  $("#export-numbers-field").hidden = scope.value !== "numbers";
  for (const row of dialog.querySelectorAll("[data-for='pdf']")) row.hidden = !pdf;
  $("#export-fit-row").hidden = !pdf || !pages.some(page => state.sources.get(page.source).kind === "image");

  const by = split.value;
  $("#export-split-field").hidden = by === "none";
  if (by !== "none") {
    $("#export-split-unit").textContent = by === "size" ? "MB ごと" : "ページごと";
    if (splitValue.dataset.by !== by) splitValue.value = by === "size" ? options.size : options.count;
    splitValue.dataset.by = by;
  }

  const locked = lock.ariaChecked === "true";
  $("#export-password-field").hidden = !locked;
  $("#export-lock-note").hidden = locked;

  // A sentence said in passing has no full stop; when two are said, the first one ends with one.
  const lines = [];
  if (scope.value !== "all") {
    lines.push(pages.length
      ? `${pages.length} ページを書き出します`
      : `ページの番号を、1 から ${state.pages.length} までで入れてください`);
  }
  if (!pdf && pages.length > 1) lines.push("1 ページを 1 つのファイルにして、名前に番号を付けて保存します");
  else if (pdf && by !== "none") lines.push("分けたファイルは、名前に番号を付けて保存します");
  say(lines.join("。"));
}

lock.addEventListener("click", () => {
  lock.ariaChecked = String(lock.ariaChecked !== "true");
  refresh();
  if (lock.ariaChecked === "true") password.focus();
});
peek.addEventListener("click", () => showPassword(password.type === "password"));
numbers.addEventListener("input", refresh);
$("#export-cancel").addEventListener("click", () => dialog.close());

/** Open the dialog with the options used last time. */
export function openExport() {
  if (!state.pages.length) return;
  const options = state.preferences.export;
  const count = selectedPages().length;
  scope.button("selected").disabled = !count;
  scope.value = chosenByHand() ? "selected" : "all"; // Pages the user chose on the desk: most likely to write those.
  numbers.value = "";
  format.value = options.format;
  split.value = options.split;
  fit.value = options.fit;
  delete splitValue.dataset.by;
  lock.ariaChecked = "false";
  password.value = "";
  showPassword(false);
  refresh();
  dialog.showModal();
  go.focus();
}

/** A default file name: the first file's name, marked as edited or merged. */
function suggestedName(pages) {
  const sources = new Set(pages.map(page => page.source));
  const first = stem(state.sources.get(pages[0].source).name);
  return sources.size > 1 ? `${first}_結合` : `${first}_編集`;
}

$("#export-form").addEventListener("submit", async event => {
  event.preventDefault();
  const pages = chosen();
  if (!pages?.length) {
    say(`ページの番号を、1 から ${state.pages.length} までで入れてください（例：1-3, 5）`, true);
    numbers.focus();
    return;
  }
  const pdf = format.value === "pdf";
  const by = pdf ? split.value : "none";
  const value = Number(splitValue.value.normalize("NFKC").replace(",", "."));
  if (by !== "none" && !(value > 0 && (by === "size" || Number.isInteger(value)))) {
    say(by === "size"
      ? "分ける大きさは、0 より大きい数で入れてください"
      : "分けるページ数は、1 以上の整数で入れてください", true);
    splitValue.focus();
    return;
  }
  const locked = pdf && lock.ariaChecked === "true";
  if (locked && !password.value) {
    say("パスワードを入れてください。付けないなら、スイッチを切ってください", true);
    password.focus();
    return;
  }

  const options = { ...state.preferences.export, format: format.value, fit: fit.value };
  if (pdf) Object.assign(options, { split: by }, by === "size" && { size: value }, by === "count" && { count: value });
  state.preferences.export = options;
  remember({ export: options });

  const request = {
    pages: pages.map(reference),
    format: format.value, split: { by, value }, fit: fit.value, password: locked ? password.value : "",
    name: suggestedName(pages),
  };
  go.disabled = true;
  try {
    let answer = await busy(() => call("export", request));
    if (answer.conflict) {
      const names = answer.conflict;
      const more = names.length > CONFLICTS_LISTED ? `\nほか ${names.length - CONFLICTS_LISTED} 件` : "";
      const listed = names.slice(0, CONFLICTS_LISTED).join("\n") + more;
      const replace = await askConfirm({ title: "同じ名前のファイルを置き換えますか？", lead: listed, yes: "置き換える" });
      if (!replace) return;
      answer = await busy(() => call("export", { ...request, path: answer.path, overwrite: true }));
    }
    if (answer.cancelled) return;
    dialog.close();
    if (pages.length === state.pages.length) markWritten(); // The whole desk is now in a file.
    const { files, oversized } = answer;
    const done = files.length === 1
      ? `「${basename(files[0])}」に書き出しました`
      : `${files.length} 個のファイルに書き出しました`;
    const note = oversized ? `（うち ${oversized} 個は、1 ページだけで ${value} MB を超えています）` : "";
    toastWritten(done + note, files[0]);
  } catch (error) {
    // The dialog lies over the notices, so a failure is said in the dialog itself.
    if (error instanceof ApiError) say(error.message, true);
    else report(error);
  } finally {
    go.disabled = false;
  }
});
