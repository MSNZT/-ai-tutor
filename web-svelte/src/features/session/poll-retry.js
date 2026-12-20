// Only the idempotent event GET can be retried. Never replay a voice upload,
// an answer, a profile mutation, or another POST on a lost response.
const RETRY_MS=[350,800,1500];
/** @param {unknown} error @param {number} failures @returns {number|null} */
export function eventRetryDelay(error,failures){
  return error instanceof TypeError && Number.isInteger(failures) && failures>=0
    ? RETRY_MS[failures]??null : null
}
