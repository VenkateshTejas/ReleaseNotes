// A short tour of the real page: a shade with a spotlight that glides from one control to the next.
// It opens by itself the first time, and again from "Show me around". app.js calls offerTour().

const STEPS = [
  {
    title: "Choose a document",
    text: "Release notes are for customers and your team. The other three stay internal.",
    show: () => [document.querySelector(".kinds")],
  },
  {
    title: "Fill this in, then write",
    text: "The tool finds the tickets and turns them into a document.",
    show: () => [document.querySelector("#release-form > .fields")],
  },
  {
    title: "See where it came from",
    text: "Select a ticket to light up what was written from it.",
    needsResult: true,
    enter: lightOneTicket,
    show: () => [litTicket(), document.querySelector(".sheet:not([hidden]) .lit")],
    leave: () => litTicket() && trace(litTicket(), false),
  },
  {
    title: "Save it as a draft",
    text: "Nothing gets published. Someone reviews the draft in Confluence first.",
    needsResult: true,
    show: () => [...document.querySelectorAll(".sheet:not([hidden]) .send:not([hidden])")],
  },
  {
    title: "Or let it run by itself",
    text: "Turn this on, and releasing a version in Jira creates the drafts for you.",
    show: () => [document.querySelector(".switch")],
  },
];
const SEEN = "relnotes-toured";
const [GLIDE, FADE_IN, FADE_OUT] = [450, 200, 150]; // milliseconds
const EASE_OUT = "cubic-bezier(0.23, 1, 0.32, 1)";
const [PADDING, RADIUS, GAP, EDGE] = [8, 10, 14, 16]; // around a control, its corners, to the card, to the window

const tour = $("tour");
const [shade, card] = [".shade", ".card"].map((s) => tour.querySelector(s));
const calm = matchMedia("(prefers-reduced-motion: reduce)");
let steps = [];
let at = -1;
let busy = false;
let now = null; // what is drawn: two spotlights and where the card is
let frame = 0;
let closing = 0;

const litTicket = () => document.querySelector('.ticket[aria-pressed="true"]');

function lightOneTicket() {
  if (litTicket()) return;
  const used = [...document.querySelectorAll(".sheet:not([hidden]) [data-tickets]")].flatMap((el) => el.dataset.tickets.split(" "));
  const ticket = [...document.querySelectorAll(".ticket[aria-pressed]")].find((b) => used.includes(b.dataset.key));
  if (ticket) trace(ticket, false);
}

const visible = (el) => Boolean(el?.getClientRects().length);

function offerTour() {
  try {
    if (localStorage.getItem(SEEN)) return;
  } catch {
    // Without storage it can't be remembered, so it is offered each time.
  }
  startTour();
}

function startTour() {
  // Only the saved sample is written for the visitor. Anything else would call Claude unasked.
  const result = !$("result").hidden || (sample && savedNotes && !$("write").disabled);
  steps = STEPS.filter((step) => (step.needsResult ? result : visible(step.show()[0])));
  [at, now, busy] = [-1, null, false];
  tour.showModal();
  go(0);
  if (!calm.matches) card.animate({ opacity: [0, 1], scale: [0.97, 1] }, { duration: FADE_IN, easing: EASE_OUT });
  shade.animate({ opacity: [0, 1] }, { duration: FADE_IN, easing: EASE_OUT });
}

async function go(to) {
  if (busy || closing) return;
  if (to >= steps.length) return endTour();
  if (steps[to].needsResult && $("result").hidden) {
    busy = true;
    await writeDocument();
    busy = false;
    if (!tour.open) return;
    if ($("result").hidden) {
      steps = steps.filter((step) => !step.needsResult); // nothing could be written
      return go(to);
    }
  }
  steps[at]?.leave?.();
  at = to;
  const { title, text, enter } = steps[at];
  enter?.();
  $("tour-count").textContent = `${at + 1} of ${steps.length}`;
  $("tour-title").textContent = title;
  $("tour-text").textContent = text;
  const last = at === steps.length - 1;
  $("tour-skip").hidden = last;
  $("tour-back").hidden = at === 0;
  $("tour-next").textContent = last ? "Done" : "Next";
  if (now) $("tour-words").animate({ opacity: [0, 1] }, { duration: FADE_IN, easing: EASE_OUT });
  glide();
}

function endTour() {
  if (closing) return;
  const fade = tour.animate({ opacity: [1, 0] }, { duration: FADE_OUT, easing: EASE_OUT, fill: "forwards" });
  closing = setTimeout(() => {
    tour.close();
    fade.cancel();
    closing = 0;
    tidyUp();
  }, FADE_OUT);
}

function tidyUp() {
  cancelAnimationFrame(frame);
  frame = 0;
  steps[at]?.leave?.();
  at = -1;
  try {
    localStorage.setItem(SEEN, "yes");
  } catch {
    // It will be offered again next time.
  }
}

// Where things go

const box = (el) => {
  const { x, y, width, height } = el.getBoundingClientRect();
  return { x: x - PADDING, y: y - PADDING, width: width + 2 * PADDING, height: height + 2 * PADDING };
};
const middle = ({ x, y, width, height }, lower) => ({ x: x + width / 2, y: y + height / 2 + lower, width: 0, height: 0 });

function around(boxes) {
  const [x, y] = [Math.min(...boxes.map((b) => b.x)), Math.min(...boxes.map((b) => b.y))];
  return { x, y, width: Math.max(...boxes.map((b) => b.x + b.width)) - x, height: Math.max(...boxes.map((b) => b.y + b.height)) - y };
}

// Under the first spotlight, or under both if it would cover the second.
function under([first, second]) {
  const [width, height] = [card.offsetWidth, card.offsetHeight];
  const x = Math.max(EDGE, Math.min(first.x, document.documentElement.clientWidth - EDGE - width));
  const y = first.y + first.height + GAP;
  const covers = second && x < second.x + second.width && x + width > second.x && y < second.y + second.height && y + height > second.y;
  return { x, y: covers ? second.y + second.height + GAP : y, width, height };
}

// The spotlights and the card for this step, as the page is scrolled now.
function measure() {
  const boxes = steps[at].show().filter(visible).slice(0, 2).map(box);
  let words = under(boxes);
  if (around([...boxes, words]).height > innerHeight - 2 * EDGE && boxes.length === 2) {
    boxes.pop(); // too far apart to see together
    words = under(boxes);
  }
  const everything = around([...boxes, words]);
  const lowest = innerHeight - EDGE - words.height;
  if (words.y > lowest) {
    const above = boxes[0].y - GAP - words.height;
    words.y = above >= EDGE ? above : lowest;
  }
  return { boxes: [boxes[0], boxes[1] ?? null], card: { x: words.x, y: words.y }, everything };
}

// How far to scroll so that the spotlights and the card fit in the window.
function scrollFor({ y, height }) {
  if (y >= EDGE && y + height <= innerHeight - EDGE) return scrollY;
  const top = Math.max(EDGE, (innerHeight - height) / 2);
  return Math.max(0, Math.min(scrollY + y - top, document.documentElement.scrollHeight - innerHeight));
}

// Movement

const between = (a, b, part) => Object.fromEntries(Object.keys(b).map((k) => [k, a[k] + (b[k] - a[k]) * part]));
const easeInOut = (t) => (t < 0.5 ? 8 * t ** 4 : 1 - (2 - 2 * t) ** 4 / 2);

function glide() {
  cancelAnimationFrame(frame);
  const [from, startScroll] = [now, scrollY];
  const endScroll = scrollFor(measure().everything);
  scrollTo({ top: endScroll, behavior: "instant" });
  const to = measure();
  if (!from || calm.matches) {
    frame = 0;
    return draw(to);
  }
  scrollTo({ top: startScroll, behavior: "instant" });
  // A second spotlight opens and closes on its own spot of the page, so the two never cross.
  const scrolled = endScroll - startScroll;
  const pairs = [0, 1].map((i) => {
    const [a, b] = [from.boxes[i], to.boxes[i]];
    return a || b ? [a ?? middle(b, scrolled), b ?? middle(a, -scrolled)] : null;
  });
  const start = performance.now();
  const tick = (time) => {
    const done = Math.max(0, Math.min(1, (time - start) / GLIDE));
    const part = easeInOut(done);
    scrollTo({ top: startScroll + scrolled * part, behavior: "instant" });
    if (done === 1) {
      frame = 0;
      return draw(to);
    }
    draw({ boxes: pairs.map((pair) => pair && between(...pair, part)), card: between(from.card, to.card, part) });
    frame = requestAnimationFrame(tick);
  };
  frame = requestAnimationFrame(tick);
}

function draw(state) {
  now = state;
  const [w, h] = [innerWidth, innerHeight];
  const outline = [[0, 0], [w, 0], [w, h], [0, h], [0, 0]];
  for (const spot of state.boxes) if (spot) outline.push(...rounded(spot), [0, 0]);
  shade.style.clipPath = `polygon(evenodd, ${outline.map(([x, y]) => `${x.toFixed(1)}px ${y.toFixed(1)}px`).join(", ")})`;
  card.style.transform = `translate(${Math.round(state.card.x)}px, ${Math.round(state.card.y)}px)`;
}

// Points around a box with round corners, back to the first one.
function rounded({ x, y, width, height }) {
  const r = Math.min(RADIUS, width / 2, height / 2);
  const corners = [[x + r, y + r, 180], [x + width - r, y + r, 270], [x + width - r, y + height - r, 0], [x + r, y + height - r, 90]];
  const points = corners.flatMap(([cx, cy, degrees]) =>
    [0, 22.5, 45, 67.5, 90].map((more) => {
      const angle = ((degrees + more) * Math.PI) / 180;
      return [cx + r * Math.cos(angle), cy + r * Math.sin(angle)];
    }),
  );
  return [...points, points[0]];
}

// Controls

$("show-tour").addEventListener("click", startTour);
$("tour-next").addEventListener("click", () => go(at + 1));
$("tour-back").addEventListener("click", () => go(at - 1));
$("tour-skip").addEventListener("click", endTour);
tour.addEventListener("cancel", (e) => {
  e.preventDefault(); // Escape: fade out first
  endTour();
});
tour.addEventListener("keydown", (e) => {
  if (e.key === "ArrowRight" && at < steps.length - 1) go(at + 1);
  if (e.key === "ArrowLeft" && at > 0) go(at - 1);
});
// Pressing Escape twice closes it without asking. This event can also arrive after it was opened again.
tour.addEventListener("close", () => !tour.open && at >= 0 && tidyUp());
for (const event of ["scroll", "resize"]) {
  addEventListener(event, () => tour.open && !frame && at >= 0 && draw(measure()));
}
