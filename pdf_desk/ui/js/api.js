/** Requests to the app's local server. The token of this run arrives in the address's fragment. */

const token = location.hash.slice(1);
/** What to say of a failure that has no sentence of its own. */
export const UNEXPECTED = "うまくいきませんでした。もう一度試してください";

/** A failure whose message is a sentence for the user. */
export class ApiError extends Error {}

/**
 * Ask the app to do something (see service.py for the actions).
 * @param {string} action
 * @param {object} [body]
 * @returns {Promise<any>} The answer; rejects with an ApiError carrying the sentence to show.
 */
export async function call(action, body = {}) {
  let response;
  try {
    response = await fetch(`/api/${action}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Desk-Token": token },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError("アプリの本体と通信できませんでした。PDF Desk を開き直してください");
  }
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(answer.error ?? UNEXPECTED);
  return answer;
}

/** Keep preferences for the next run. When they cannot be kept, the page goes on as it is. */
export const remember = preferences => call("remember", { preferences }).catch(() => {});

/** The address of a page's picture, `width` pixels wide. A page never changes, so the web view caches it. */
export const pageImage = (source, index, width) => `/api/sources/${source}/pages/${index}?w=${width}&t=${token}`;
