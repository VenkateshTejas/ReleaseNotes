const $ = (id) => document.getElementById(id);
const sheets = Object.fromEntries(
  [...document.querySelectorAll(".sheet")].map((el) => [el.dataset.audience, el]),
);
let session = "";
let spaces = [];
let run = 0; // answers from an earlier run are ignored
let watch = 0; // the same, for automatic drafts
let sample = false;
let savedNotes = false; // the sample, without Claude
let extras = {}; // by project: what to suggest adding
let today = "";

const KINDS = {
  release: {
    action: "Write release notes",
    hint: "One version for customers and one for your team.",
    options: "Add tickets and pages, or keep some internal",
  },
  week: {
    action: "Write weekly status",
    hint: "For internal stakeholders only: what was finished in these seven days, what is in progress, and what needs attention.",
  },
  incident: {
    action: "Write incident report",
    hint: "For internal stakeholders only: impact, timeline, cause, fix and follow-up work, from the incident's ticket, comments, linked tickets and pages.",
    options: "Add tickets and pages",
  },
  change: {
    action: "Write change record",
    hint: "For internal stakeholders only: what the release changes, the risk of each change and how to undo it, for someone to approve.",
    options: "Add tickets and pages",
  },
};
const kind = () => document.querySelector("[name=kind]:checked").value;

async function call(path, data) {
  if (window.website) return window.website(path, data); // the public website has no app behind it
  let response;
  try {
    response = await fetch(`/api/${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Session": session },
      body: JSON.stringify(data),
    });
  } catch {
    throw new Error("The app isn't running any more. Start it again, then reload this page.");
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

function make(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text) el.textContent = text;
  return el;
}

const plural = (n, noun) => `${n} ${noun}${n === 1 ? "" : "s"}`;

// Connect

async function connect(data, button) {
  $("connect-error").textContent = "";
  const buttons = document.querySelectorAll("#connect button");
  const label = button.textContent;
  buttons.forEach((b) => (b.disabled = true));
  button.textContent = "Connecting…";
  try {
    const site = await call("connect", data);
    if (!site.projects.length) throw new Error("This account can't see any Jira projects.");
    session = site.session;
    // Team spaces first. A personal space's key is only a long ID, so it isn't shown.
    const personal = (s) => s.key.startsWith("~");
    spaces = site.spaces.sort((a, b) => personal(a) - personal(b));
    sample = site.sample;
    savedNotes = site.saved_notes;
    extras = site.extras;
    today = site.today;
    $("ending").value = today;
    $("incident").value = site.incident;
    stopWatching();
    $("auto-list").replaceChildren();
    $("auto").disabled = !spaces.length;
    if ($("token")) $("token").value = "";
    $("site-name").textContent = site.site;
    $("sample-tag").hidden = !site.sample;
    fill($("project"), site.projects.map((p) => [p.key, `${p.name} (${p.key})`, p.name]));
    fill($("space"), spaces.map((s) => [s.id, `${s.name} (${personal(s) ? "personal space" : s.key})`]));
    $("tickets").value = $("pages").value = "";
    $("labels").value = site.labels;
    $("options").open = false;
    $("result").hidden = true;
    $("release-error").textContent = "";
    $("connect").hidden = true;
    $("work").hidden = false;
    document.querySelector("[name=kind][value=release]").checked = true;
    showKind();
    await loadVersions();
    $("version").focus();
    offerTour();
  } catch (error) {
    $("connect-error").textContent = error.message;
  } finally {
    buttons.forEach((b) => (b.disabled = false));
    button.textContent = label;
  }
}

function fill(select, options) {
  select.replaceChildren(
    ...options.map(([value, text, name]) => {
      const option = new Option(text, value);
      if (name) option.dataset.name = name;
      return option;
    }),
  );
}

// Show the fields that this kind of document needs.
function showKind() {
  const chosen = kind();
  document.querySelectorAll("[data-for]").forEach((el) => (el.hidden = !el.dataset.for.split(" ").includes(chosen)));
  $("kind-hint").textContent = KINDS[chosen].hint;
  $("options-title").textContent = KINDS[chosen].options ?? "";
  $("write").textContent = KINDS[chosen].action;
  $("release-error").textContent = "";
  suggestExtras();
  allowWriting();
}

function suggestExtras() {
  if (!sample) return;
  const found = kind() === "release" ? extras[$("project").value] : undefined;
  $("tickets").value = found?.tickets ?? "";
  $("pages").value = found?.pages ?? "";
  $("options").open = Boolean(found);
}

function allowWriting() {
  const needsRelease = ["release", "change"].includes(kind());
  $("write").disabled = needsRelease && !$("version").value;
}

async function loadVersions() {
  const project = $("project").value;
  suggestExtras();
  $("release-error").textContent = "";
  fill($("version"), []);
  allowWriting();
  try {
    const { versions } = await call("versions", { project });
    if (project !== $("project").value) return;
    fill($("version"), versions.map((v) => [v.name, v.date ? `${v.name}, ${longDate(v.date)}` : v.name]));
    allowWriting();
    if (!versions.length && $("write").disabled) {
      $("release-error").textContent = "This project has no releases. Add one in Jira and set it as the fix version on your tickets.";
    }
  } catch (error) {
    $("release-error").textContent = error.message;
  }
}

function longDate(value) {
  const [year, month, day] = value.split("-").map(Number);
  return new Date(year, month - 1, day).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
}

$("use-sample").addEventListener("click", (e) => connect({ kind: "sample" }, e.currentTarget));
$("use-saved")?.addEventListener("click", (e) => connect({ kind: "saved" }, e.currentTarget));
$("connect-form")?.addEventListener("submit", (e) => {
  e.preventDefault();
  const { site, email, token } = Object.fromEntries(new FormData(e.currentTarget));
  connect({ kind: "new", site, email, token }, e.submitter);
});
$("disconnect").addEventListener("click", () => {
  run += 1;
  stopWatching();
  session = "";
  $("write").disabled = false;
  $("work").hidden = true;
  $("connect").hidden = false;
});
$("project").addEventListener("change", loadVersions);
document.querySelectorAll("[name=kind]").forEach((radio) => radio.addEventListener("change", () => {
  // Whatever was being written belongs to the earlier choice.
  run += 1;
  $("result").hidden = true;
  if ($("auto").checked) {
    stopWatching();
    call("watch", { on: false }).catch(() => {});
  }
  showKind();
}));

// Write

$("release-form").addEventListener("submit", (e) => {
  e.preventDefault();
  writeDocument();
});

async function writeDocument() {
  const current = ++run;
  const chosen = kind();
  const button = $("write");
  button.disabled = true;
  button.textContent = "Reading tickets…";
  $("release-error").textContent = "";
  $("result").hidden = true;
  try {
    const settings = {
      project: $("project").value,
      product: $("project").selectedOptions[0].dataset.name,
      version: $("version").value,
      tickets: $("tickets").value,
      pages: $("pages").value,
    };
    if (chosen !== "release") {
      const found = await call("collect-report", { ...settings, kind: chosen, ending: $("ending").value, incident: $("incident").value });
      if (current !== run) return;
      if (found.nothing) throw new Error(found.nothing);
      showSources(found);
      showSheets("report");
      button.textContent = "Writing…";
      await write("report", found.must_cover, current);
      return;
    }
    const release = await call("collect", { ...settings, labels: $("labels").value });
    if (current !== run) return;
    const covered = release.tickets.filter((t) => t.state !== "left out");
    if (!covered.length) throw new Error("This release has no finished tickets yet.");
    showSources(release);
    showSheets("external", "internal");
    button.textContent = "Writing…";
    const forCustomers = covered.filter((t) => t.state === "both").length;
    await Promise.all([
      write("external", forCustomers, current),
      write("internal", covered.length, current),
    ]);
  } catch (error) {
    if (current === run) $("release-error").textContent = error.message;
  } finally {
    if (current === run) {
      allowWriting();
      button.textContent = KINDS[chosen].action;
    }
  }
}

function showSheets(...audiences) {
  for (const [audience, sheet] of Object.entries(sheets)) sheet.hidden = !audiences.includes(audience);
  $("result").classList.toggle("single", audiences.length === 1);
  $("result").hidden = false;
}

function showSources({ tickets, pages, warnings }) {
  $("ticket-list").replaceChildren(
    ...tickets.map((ticket) => {
      const button = make("button", "ticket");
      button.type = "button";
      button.dataset.key = ticket.key;
      button.dataset.depth = Math.min(ticket.depth, 3);
      const top = make("span", "top");
      top.append(make("span", "key", ticket.key));
      button.append(top, make("span", "summary", ticket.summary));
      if (ticket.parent) button.append(make("span", "why", `Part of ${ticket.parent}`));
      if (ticket.state === "left out") {
        button.disabled = true;
        button.append(make("span", "why", `Left out: ${ticket.reason}`));
      } else {
        button.setAttribute("aria-pressed", "false");
        button.addEventListener("click", () => trace(button));
        if (ticket.state === "both") top.append(make("span", "goes customers", "Customers"));
        if (ticket.state !== "report") top.append(make("span", "goes team", "Team"));
        if (ticket.about) button.append(make("span", "why", ticket.about));
        if (ticket.state === "internal") button.append(make("span", "why", ticket.label_on === "ticket" ? "Kept internal by label" : "Kept internal by its parent's label"));
        if (ticket.added && !ticket.about) button.append(make("span", "why", "Added by you"));
      }
      const li = make("li");
      li.append(button);
      return li;
    }),
  );
  $("page-list").replaceChildren(
    ...(pages.length ? pages : [{ title: "None", from: [] }]).map((page) => {
      const li = make("li", "", page.title);
      const why = page.from.length ? `Linked from ${page.from.join(", ")}` : page.added ? "Added by you" : "";
      if (why) li.append(make("span", "why", why));
      return li;
    }),
  );
  $("warnings").replaceChildren(...warnings.map((text) => make("li", "", text)));
}

async function write(audience, count, current) {
  const sheet = sheets[audience];
  const [status, send, page] = [".status", ".send", ".page"].map((s) => sheet.querySelector(s));
  sheet.classList.remove("problem");
  send.disabled = true;
  send.hidden = false;
  if (!count && audience === "external") {
    status.textContent = "Every ticket in this release is internal.";
    send.hidden = true;
    page.replaceChildren(make("p", "waiting", "There's nothing to tell customers about this release."));
    return;
  }
  status.textContent = count ? `Writing from ${plural(count, "ticket")}…` : "Writing…";
  page.replaceChildren(make("p", "waiting", "Claude is reading the tickets and pages. A large release can take a few minutes."));
  try {
    const notes = await call("write", { audience });
    if (current !== run) return;
    showNotes(audience, count, notes);
    send.disabled = notes.leaks.length > 0 || !spaces.length;
    if (!spaces.length) status.textContent += " This account can't see a Confluence space to save drafts in.";
  } catch (error) {
    if (current !== run) return;
    sheet.classList.add("problem");
    status.textContent = "These notes weren't written.";
    page.replaceChildren(make("p", "error", error.message));
  }
}

function showNotes(audience, count, notes) {
  const sheet = sheets[audience];
  const [status, page] = [".status", ".page"].map((s) => sheet.querySelector(s));
  page.innerHTML = notes.html; // built and escaped by render.py
  page.querySelectorAll("a").forEach((a) => Object.assign(a, { target: "_blank", rel: "noreferrer" }));
  page.prepend(make("h1", "", notes.title));
  const problems = notes.leaks.map((leak) => `Found ${leak}.`);
  if (notes.unknown.length) problems.push(`Mentions tickets that weren't read: ${notes.unknown.join(", ")}.`);
  if (notes.unsourced.length) problems.push(`No ticket behind: ${notes.unsourced.join(", ")}.`);
  problems.push(...notes.problems.map((problem) => `Check this: ${problem}`));
  if (notes.missing.length && audience !== "external") problems.push(`${savedNotes ? "The sample's saved notes don't cover" : "Doesn't cover"} ${notes.missing.join(", ")}.${savedNotes ? " With your own site, Claude writes about every ticket." : ""}`);
  sheet.classList.toggle("problem", problems.length > 0);
  const used = count - notes.missing.length;
  const checked = {
    external: " No ticket keys or internal links found.",
    report: " Every number and time in it is in the tickets or pages.",
  }[audience] ?? "";
  status.textContent = problems.join(" ") || `${count ? `Covers ${used} of ${plural(count, "ticket")}.` : ""}${checked}`.trim();
  if (audience === "external") markUnused(notes.missing);
}

function markUnused(keys) {
  for (const key of keys) {
    const button = document.querySelector(`.ticket[data-key="${CSS.escape(key)}"]`);
    button?.querySelector(".customers")?.remove();
    button?.append(make("span", "why", "Nothing in it for customers"));
  }
}

function trace(button, scroll = true) {
  const on = button.getAttribute("aria-pressed") !== "true";
  document.querySelectorAll(".ticket[aria-pressed]").forEach((b) => b.setAttribute("aria-pressed", String(on && b === button)));
  document.querySelectorAll(".lit").forEach((el) => el.classList.remove("lit"));
  if (!on) return;
  const items = [...document.querySelectorAll(".page [data-tickets]")].filter((el) => el.dataset.tickets.split(" ").includes(button.dataset.key));
  items.forEach((el) => el.classList.add("lit"));
  if (!scroll) return;
  const smooth = !matchMedia("(prefers-reduced-motion: reduce)").matches;
  items[0]?.scrollIntoView({ block: "center", behavior: smooth ? "smooth" : "auto" });
}

for (const [audience, sheet] of Object.entries(sheets)) {
  const [status, send] = [".status", ".send"].map((s) => sheet.querySelector(s));
  send.addEventListener("click", async () => {
    const current = run;
    send.disabled = true;
    send.textContent = "Creating draft…";
    try {
      const { url } = await call("draft", { audience, space: $("space").value });
      if (current !== run) return;
      send.hidden = true;
      showCreated(status, url, "Draft created. ");
    } catch (error) {
      if (current !== run) return;
      status.textContent = error.message;
      send.disabled = false;
    } finally {
      send.textContent = "Create draft in Confluence";
    }
  });
}

// Automatic drafts

function stopWatching() {
  watch += 1;
  $("auto").checked = false;
  $("auto-on").hidden = true;
}

$("auto").addEventListener("change", () => {
  if ($("auto").checked) {
    $("auto-list").replaceChildren();
    startWatching();
  } else {
    stopWatching();
    call("watch", { on: false }).catch(() => {});
  }
});

for (const id of ["project", "space", "labels"]) {
  $(id).addEventListener("change", () => $("auto").checked && startWatching());
}

async function startWatching() {
  const current = ++watch;
  const { name } = $("project").selectedOptions[0].dataset;
  $("release-sample").hidden = !sample;
  $("release-sample").textContent = "Release in the sample Jira";
  $("release-sample").disabled = true;
  $("auto-status").textContent = "Turning on…";
  $("auto-on").hidden = false;
  try {
    const { can_release: version } = await call("watch", { on: true, project: $("project").value, product: name, space: $("space").value, labels: $("labels").value });
    if (current !== watch) return;
    $("auto-status").textContent = `Watching ${name} for any new release. Drafts will go to ${$("space").selectedOptions[0].text} while this page is open. Extra tickets and pages aren't included.`;
    $("release-sample").textContent = `Release ${version} in the sample Jira`;
    $("release-sample").disabled = false;
    keepChecking(current);
  } catch (error) {
    if (current !== watch) return;
    stopWatching();
    $("auto-list").replaceChildren(make("li", "error", error.message));
  }
}

$("release-sample").addEventListener("click", async (e) => {
  e.currentTarget.disabled = true;
  try {
    await call("release-sample", {});
  } catch (error) {
    $("auto-list").prepend(make("li", "error", error.message));
  }
});

async function keepChecking(current) {
  const [status, connection] = [$("auto-status").textContent, session];
  while (current === watch) {
    try {
      const { found } = await call("check", {});
      if (connection !== session) return;
      found.forEach(announce); // even if it was turned off meanwhile: the drafts exist
      if (current !== watch) return;
      $("auto-status").textContent = status;
    } catch (error) {
      if (current !== watch) return;
      $("auto-status").textContent = `Couldn't check Jira: ${error.message} Trying again soon.`;
    }
    await new Promise((done) => setTimeout(done, sample ? 1500 : 60000));
  }
}

function announce(found) {
  const made = Object.keys(found.created).length;
  const result = made === 2 ? "Both drafts are ready to review." : made ? "One draft is ready to review." : "";
  const li = make("li", "", [`${found.product} ${found.version} was released.`, result, found.problem].filter(Boolean).join(" "));
  $("auto-list").prepend(li);
  if (!Object.keys(found.notes).length) return;
  const button = make("button", "", "Show the notes");
  button.type = "button";
  button.addEventListener("click", () => showFound(found));
  li.append(button);
  if (kind() === "release" && $("result").hidden && !$("write").disabled) showFound(found);
}

function showFound({ release, notes, created }) {
  run += 1;
  allowWriting();
  $("write").textContent = KINDS[kind()].action;
  $("release-error").textContent = "";
  showSources(release);
  const covered = release.tickets.filter((t) => t.state !== "left out");
  for (const audience of ["external", "internal"]) {
    const sheet = sheets[audience];
    const [status, send, page] = [".status", ".send", ".page"].map((s) => sheet.querySelector(s));
    send.hidden = true;
    sheet.classList.remove("problem");
    if (!notes[audience]) {
      status.textContent = "Nothing new was written for this version.";
      page.replaceChildren();
      continue;
    }
    const count = audience === "internal" ? covered.length : covered.filter((t) => t.state === "both").length;
    showNotes(audience, count, notes[audience]);
    if (audience in created) showCreated(status, created[audience], "Written automatically. ");
  }
  showSheets("external", "internal");
}

function showCreated(status, url, lead) {
  status.textContent = lead;
  const link = make("a", "", sample ? "Open it in the sample Confluence" : "Open it in Confluence");
  Object.assign(link, { href: url, target: "_blank", rel: "noreferrer" });
  status.append(link);
}

if (!window.website) {
  fetch("/api/start")
    .then((r) => r.json())
    .then(({ saved_site: site }) => {
      if (!site) return;
      $("use-saved").textContent = `Connect to ${site.replace("https://", "")}`;
      $("saved").hidden = false;
    });
}
