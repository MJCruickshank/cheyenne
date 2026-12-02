// JOBS: the "Active processes" bar above the timeline. Long-running analyses (ship detection,
// burn mapping, time-lapses, coherent change detection) register here, report progress, and can
// be cancelled from the bar whichever panel is open.

import { $, h } from './util.js';
import { every } from './schedule.js';

const jobs = new Map();
let seq = 0, frame = 0;

const elapsed = (ms) => {
  const s = Math.round(ms / 1000);
  return s < 60 ? `${s} S` : `${Math.floor(s / 60)} MIN ${String(s % 60).padStart(2, '0')} S`;
};

function bar() {
  let el = $('#jobs');
  if (!el) {
    el = h('section', { id: 'jobs', class: 'panel', 'aria-label': 'Active processes', 'aria-live': 'polite', hidden: true });
    document.body.append(el);
  }
  return el;
}

function paint() {
  frame = 0;
  const el = bar();
  const list = [...jobs.values()];
  el.hidden = !list.length;
  if (!list.length) { el.replaceChildren(); return; }
  const running = list.filter((j) => j.state === 'running').length;
  el.replaceChildren(
    h('div', { class: 'jb-head' }, h('span', null, 'ACTIVE PROCESSES'), h('span', { class: 'ct' }, running ? `${running} RUNNING` : 'FINISHED')),
    ...list.map((j) => h('div', { class: `jb-row ${j.state}` },
      h('div', { class: 'jb-top' },
        h('span', { class: 'jb-title', title: j.title }, j.title),
        h('span', { class: 'jb-time' }, j.state === 'running' ? `${Math.round(j.progress * 100)}%  ${elapsed(Date.now() - j.t0)}` : j.state === 'done' ? 'DONE' : j.state === 'failed' ? 'FAILED' : 'CANCELLED'),
        j.state === 'running' && j.cancel ? h('button', { class: 'x', title: 'Cancel', onclick: () => j.cancel() }, 'X')
          : h('button', { class: 'x', title: 'Dismiss', onclick: () => { jobs.delete(j.id); paint(); } }, 'X')),
      h('div', { class: 'jb-prog' }, h('i', { style: { width: `${Math.round(j.progress * 100)}%` } })),
      h('div', { class: 'jb-note', title: j.note }, j.note))),
  );
}

function schedule() {
  if (!frame) frame = requestAnimationFrame(paint);
}

every(1000, schedule, { when: () => [...jobs.values()].some((j) => j.state === 'running') });

/**
 * Registers a running process. Returns { update(progress 0..1, note), done(note), fail(note), cancelled() }.
 * `cancel` is called when the user presses X in the bar.
 */
export function startJob(title, cancel) {
  const id = ++seq;
  const j = { id, title, cancel, progress: 0, note: 'STARTING…', state: 'running', t0: Date.now() };
  jobs.set(id, j);
  schedule();
  const finish = (state, note, keep) => {
    Object.assign(j, { state, note: note || j.note });
    if (state === 'done') j.progress = 1;
    schedule();
    setTimeout(() => { if (jobs.get(id) === j) { jobs.delete(id); schedule(); } }, keep);
  };
  return {
    update(progress, note) { if (j.state !== 'running') return; j.progress = Math.max(0, Math.min(1, progress)); if (note) j.note = note; schedule(); },
    done(note) { finish('done', `${note || 'FINISHED'} (${elapsed(Date.now() - j.t0)})`, 12000); },
    fail(note) { finish('failed', note, 30000); },
    cancelled() { finish('cancelled', 'CANCELLED', 4000); },
  };
}

/** Number of processes still running. */
export const runningJobs = () => [...jobs.values()].filter((j) => j.state === 'running').length;
