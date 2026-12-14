// Plan and readiness are independent views; one failure must not hide the other.
export function readAttachmentPanel({ plan, readiness, onPlan, onReadiness, onPlanError, onReadinessError, timeoutMs = 45000 }) {
  function bounded(request, success, failure) {
    const controller = new AbortController();
    let timer;
    const deadline = new Promise((_, reject) => {
      timer = setTimeout(() => { controller.abort(); reject(new Error('panel_read_timeout')); }, timeoutMs);
    });
    return Promise.race([Promise.resolve().then(() => request(controller.signal)), deadline])
      .then(success).catch(failure).finally(() => clearTimeout(timer));
  }
  return Promise.allSettled([
    bounded(plan, onPlan, onPlanError),
    bounded(readiness, onReadiness, onReadinessError),
  ]);
}
