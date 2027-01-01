// What changes, as it changes (D262): serve's event stream (/api/events, Server-Sent Events), one per browser. The
// tab holding the lock "kept-events" opens it and passes each event to the others (BroadcastChannel); when that tab
// closes, another takes the lock and the stream over, asking from the last event seen. A browser opens at most six
// connections to one site: one stream per tab would take them all with six tabs open. Without locks (a page not on
// localhost), each tab has its own stream.
//
//   import { on } from '@kept/events.js';
//   on(['kept/chat/*', 'kept/run/ended'], () => this.load());   // called once for a burst; returns a function to stop
//
// A topic pattern is a topic, '*', or one ending in '/*' (the topics under it). An event says what changed, not the
// state: whoever hears one reads the state again. After a gap (the page away longer than serve keeps events, or
// serve started anew) every listener is called, as everything may have changed.

const GAP = 'kept/events/gap', HELLO = 'kept/events/hello';
const listeners = new Set();
let last = 0;  // the last event this tab has seen: where a stream it opens starts from
let started = false;

const matches = (pattern, topic) => pattern === '*' || pattern === topic
  || (pattern.endsWith('/*') && topic.startsWith(pattern.slice(0, -1)));

function deliver(event) {
  if (event.id) last = Math.max(last, event.id);
  if (event.topic === HELLO) return;
  for (const l of [...listeners]) {
    if (event.topic === GAP || l.patterns.some(p => matches(p, event.topic))) l.hear(event);
  }
}

function open(channel) {
  const source = new EventSource('/api/events' + (last ? `?since=${last}` : ''));
  source.onmessage = e => {
    let event;
    try { event = { ...JSON.parse(e.data), id: Number(e.lastEventId) || 0 }; } catch (err) { return; }
    deliver(event);
    channel?.postMessage(event);
  };
  // onerror: EventSource comes back by itself, naming the last event it had (Last-Event-ID)
}

function start() {
  if (started) return;
  started = true;
  const channel = 'BroadcastChannel' in window ? new BroadcastChannel('kept-events') : null;
  if (channel) channel.onmessage = e => deliver(e.data);
  if (channel && navigator.locks) {
    // held while this tab lives: the promise never settles, so the lock passes on only when the tab closes
    navigator.locks.request('kept-events', () => new Promise(() => open(channel)));
  } else {
    open(null);
  }
}

/** Call `fn(event)` for the events of these topics; a burst (within `settle` ms) calls it once, with the last;
 * `settle` 0: each event, as it comes (what each says matters: which card's files came). */
export function on(topics, fn, settle = 250) {
  const patterns = [].concat(topics);
  let timer = null, pending = null;
  const listener = {
    patterns,
    hear(event) {
      if (settle <= 0) {
        try { fn(event); } catch (err) { console.error('kept events:', err); }
        return;
      }
      pending = event;
      if (timer) return;
      timer = setTimeout(() => {
        timer = null;
        try { fn(pending); } catch (err) { console.error('kept events:', err); }
      }, settle);
    },
  };
  listeners.add(listener);
  start();
  return () => { listeners.delete(listener); clearTimeout(timer); };
}
