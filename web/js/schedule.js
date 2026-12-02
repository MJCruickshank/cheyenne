// One timer for the board's repeating work. Each job runs every `ms` while its `when()` holds.
// In a background tab a job is skipped (unless it asks to run in the background, as alert checks
// do) and runs as soon as the tab is visible again. One setTimeout is armed for the next job due.

const jobs = new Set();
let timer = null;

function arm() {
  clearTimeout(timer);
  timer = null;
  if (!jobs.size) return;
  let due = Infinity;
  for (const j of jobs) due = Math.min(due, j.next);
  timer = setTimeout(tick, Math.max(0, due - Date.now()));
}

function run(j) {
  try { if (j.when()) j.fn(); } catch (e) { console.error(e); }
}

function tick() {
  const now = Date.now();
  for (const j of [...jobs]) {
    if (j.next > now || !jobs.has(j)) continue;
    j.next = now + j.ms;
    if (document.hidden && !j.background) { j.late = true; continue; }
    run(j);
  }
  arm();
}

/**
 * Run `fn` every `ms` milliseconds. Options: `when` (skip while it returns false), `background`
 * (keep running in a hidden tab), `now` (also run once straight away). Returns a function that
 * stops the job.
 */
export function every(ms, fn, { when = () => true, background = false, now = false } = {}) {
  const job = { ms, fn, when, background, next: Date.now() + ms, late: false };
  jobs.add(job);
  if (now) run(job);
  arm();
  return () => { jobs.delete(job); arm(); };
}

document.addEventListener('visibilitychange', () => {
  if (document.hidden) return;
  let any = false;
  for (const j of jobs) if (j.late) { j.late = false; j.next = 0; any = true; }
  if (any) tick();
});

/** Stop a job started with every(); null or undefined is ignored. */
export const stop = (handle) => { if (typeof handle === 'function') handle(); };
