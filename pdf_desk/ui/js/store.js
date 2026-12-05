/**
 * The desk's state: the files laid on it, the pages in the order they will be written, and which are chosen.
 * The page owns the arrangement (the app only holds the files), so undoing is a matter of keeping earlier arrays.
 *
 * @typedef {{id: string, name: string, kind: "pdf"|"image", locked: boolean,
 *            pages: {width: number, height: number}[]}} Source
 * @typedef {{key: string, source: string, index: number, rotation: number}} Page
 *   `rotation` is in degrees clockwise and is not wrapped to 0..359, so that a turn always animates the short way.
 */

const HISTORY = 100; // Arrangements kept for undoing

export const state = {
  /** @type {Map<string, Source>} */ sources: new Map(),
  /** @type {Page[]} Never changed in place: every edit makes a new array (and new objects for changed pages). */
  pages: [],
  /** @type {Set<string>} Keys of the chosen pages */ selected: new Set(),
  /**
   * @type {string|null} The page a range selection starts from. As in Explorer, it outlasts letting the selection go,
   * and when its page leaves the desk it passes to the page that takes its place.
   */
  anchor: null,
  /** @type {string|null} The page the selection was last moved to: the arrow keys step from it */ focus: null,
  /**
   * `zoom` is the width of a page on the desk in pixels (main.js starts it at the style sheet's --thumb); `theme` is
   * "system" (the look follows Windows), "light" or "dark".
   */
  preferences: {
    zoom: 0, theme: "system", cutFormat: "svg",
    export: { format: "pdf", split: "none", size: 10, count: 1, fit: "keep" },
  },
};

/** Fires "change" after the pages or the selection changed. */
export const events = new EventTarget();
const changed = () => events.dispatchEvent(new Event("change"));

/** @type {{pages: Page[], selected: Set<string>}[]} */
const past = [];
/** @type {typeof past} */
const future = [];
let serial = 0;
let edits = 0;
/**
 * The arrangement with nothing to lose: files just laid on an empty desk, or pages just written (also when undo returns
 * to it).
 */
let settled = state.pages;
/** The selection made by laying files on the desk (not by the user's hand), while it is still the selection. */
let landed = null;

/** A number that changes with every edit of the pages (undo and redo too), to tell whether one came since. */
export const editCount = () => edits;

/** Whether the desk holds work that would be lost: pages arranged since they were laid or last written out. */
export const unsaved = () => state.pages.length > 0 && state.pages !== settled;

/** Note that the desk was written out as it is. */
export function markWritten() {
  settled = state.pages;
  changed();
}

const snapshot = () => ({ pages: state.pages, selected: new Set(state.selected) });

/** The page that takes the place of a page gone from the desk: the next one that stayed, or else the one before. */
function successor(key, before, keys) {
  const at = before.findIndex(page => page.key === key);
  if (at < 0) return null;
  const stays = page => keys.has(page.key);
  return (before.slice(at + 1).find(stays) ?? before.slice(0, at).findLast(stays))?.key ?? null;
}

/** Lay out these pages: the anchor follows its page or the one in its place, the focus is let go with its page. */
function lay(pages) {
  const keys = new Set(pages.map(page => page.key));
  if (!keys.has(state.anchor)) state.anchor = successor(state.anchor, state.pages, keys);
  if (!keys.has(state.focus)) state.focus = null;
  state.pages = pages;
  return keys;
}

function restore({ pages, selected }) {
  edits++;
  lay(pages);
  state.selected = selected;
  changed();
}

/** Replace the pages, remembering the arrangement before for undo. The selection keeps only pages still there. */
function commit(pages, selected = state.selected) {
  past.push(snapshot());
  if (past.length > HISTORY) past.shift();
  future.length = 0;
  const first = !state.pages.length;
  const keys = lay(pages);
  state.selected = new Set([...selected].filter(key => keys.has(key)));
  edits++;
  // Files laid on an empty desk start the history: there is nothing before them to go back to.
  if (first) {
    settled = pages;
    past.length = future.length = 0;
  }
  changed();
}

/** Whether there is an edit to undo, or one to redo. */
export const canUndo = () => past.length > 0;
export const canRedo = () => future.length > 0;

export function undo() {
  if (!past.length) return;
  future.push(snapshot());
  restore(past.pop());
}

export function redo() {
  if (!future.length) return;
  past.push(snapshot());
  restore(future.pop());
}

// --- Edits -----------------------------------------------------------------------------------------------------------

/**
 * Lay every page of the sources on the desk at a position (at the end by default), and choose them unless the desk
 * was empty.
 */
export function addSources(sources, at = state.pages.length) {
  const added = sources.flatMap(source => {
    state.sources.set(source.id, source);
    return source.pages.map((_, index) => ({ key: `p${++serial}`, source: source.id, index, rotation: 0 }));
  });
  if (!added.length) return;
  const position = Math.max(0, Math.min(at, state.pages.length));
  commit([...state.pages.slice(0, position), ...added, ...state.pages.slice(position)],
    new Set(state.pages.length ? added.map(page => page.key) : []));
  landed = state.selected;
}

/** Turn pages by a multiple of 90 degrees (clockwise when positive). */
export function rotate(keys, degrees) {
  if (!keys.size) return;
  commit(state.pages.map(page => keys.has(page.key) ? { ...page, rotation: page.rotation + degrees } : page));
}

/** Take pages off the desk. */
export function remove(keys) {
  if (!keys.size) return;
  commit(state.pages.filter(page => !keys.has(page.key)));
}

/** Move pages, keeping their order among themselves, so that they start at position `to` of the current order. */
export function move(keys, to) {
  const staying = page => !keys.has(page.key);
  const next = [...state.pages.slice(0, to).filter(staying), ...state.pages.filter(page => keys.has(page.key)),
    ...state.pages.slice(to).filter(staying)];
  if (next.some((page, position) => page !== state.pages[position])) commit(next);
}

/** Take every page off the desk. */
export function clear() {
  if (state.pages.length) commit([]);
}

// --- The selection ---------------------------------------------------------------------------------------------------

/** Choose exactly these pages. Choosing none keeps the anchor, as Explorer does. */
export function select(keys, anchor = keys.at(-1) ?? state.anchor) {
  state.selected = new Set(keys);
  state.anchor = anchor;
  state.focus = keys.length ? anchor : null;
  changed();
}

/** Add a page to the selection, or take it out. */
export function toggle(key) {
  const selected = new Set(state.selected);
  if (!selected.delete(key)) selected.add(key);
  state.selected = selected;
  state.anchor = state.focus = key;
  changed();
}

/** Choose every page from the anchor to this one. */
export function selectTo(key) {
  const keys = state.pages.map(page => page.key);
  const from = Math.max(0, keys.indexOf(state.anchor));
  const to = keys.indexOf(key);
  state.selected = new Set(keys.slice(Math.min(from, to), Math.max(from, to) + 1));
  state.focus = key;
  changed();
}

export const selectAll = () => select(state.pages.map(page => page.key), state.anchor);

/** The keys of the pages of one file that are on the desk. */
export const keysOf = source => state.pages.filter(page => page.source === source).map(page => page.key);

/** Whether the user chose the chosen pages. (Pages just laid on the desk are chosen only to show where they landed.) */
export const chosenByHand = () => state.selected.size > 0 && state.selected !== landed;

/** The chosen pages, in the order of the desk. */
export const selectedPages = () => state.pages.filter(page => state.selected.has(page.key));

/** A page's rotation as 0, 90, 180 or 270. */
export const quarter = page => ((page.rotation % 360) + 360) % 360;

/** Whether a page lies on its side: turned a quarter to the left or to the right. */
export const sideways = page => quarter(page) % 180 === 90;

/** A page as the app is asked for it: which page of which file, turned by how much. */
export const reference = page => ({ source: page.source, index: page.index, rotation: quarter(page) });

/** The proportions of a page as displayed (width over height), its own turn included. */
export function aspect(page) {
  const { width, height } = state.sources.get(page.source).pages[page.index];
  return sideways(page) ? height / width : width / height;
}
