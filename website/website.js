// Stands in for the app on the website, where there is no app to ask. The answers were recorded from
// the real one when the website was built (see build_site.py). Drafts and releases a visitor makes
// are remembered in their own browser.

{
  const memory = {
    read(name, otherwise) {
      try {
        return JSON.parse(localStorage.getItem(`relnotes-${name}`)) ?? otherwise;
      } catch {
        return otherwise; // storage is blocked, or holds something else
      }
    },
    write(name, value) {
      try {
        localStorage.setItem(`relnotes-${name}`, JSON.stringify(value));
      } catch {
        // Without storage, a draft still opens from its link.
      }
    },
  };

  window.website = (() => {
    let index;
    let current; // the answer for what was read last
    let reading = 0;
    let auto; // automatic drafts, while they are on

    async function load(name) {
      const response = await fetch(`answers/${name}.json`).catch(() => null);
      if (!response?.ok) throw new Error("The sample didn't load. Check your internet connection, then try again.");
      return response.json();
    }

    async function read(name, otherwise) {
      if (!index.answers.includes(name)) throw new Error(otherwise);
      const mine = ++reading;
      const answer = await load(name);
      if (mine === reading) current = answer; // a slow answer never replaces a newer one
      return answer.found;
    }

    const words = (text) => text.split(/[\s,]+/).filter(Boolean);
    const ticketKey = (text) => text.trim().replace(/\/+$/, "").split("/").pop().toUpperCase();
    const pageId = (text) => text.match(/\/pages\/(\d+)/)?.[1] ?? text;

    function hidden(labels) {
      const label = index.connection.labels;
      return labels.split(",").some((x) => x.trim().toLowerCase() === label) ? label : "all";
    }

    function remember(title, url) {
      const id = url.match(/(\d+)\.html$/)[1];
      const others = memory.read("drafts", []).filter((draft) => draft.id !== id);
      memory.write("drafts", [{ id, title }, ...others].slice(0, 50));
    }

    const questions = {
      async connect() {
        index ??= await load("index");
        memory.write("released", null);
        return index.connection;
      },

      versions: ({ project }) => ({ versions: index.versions[project] }),

      async collect({ project, version, labels, tickets, pages }) {
        const extra = new Set([...words(tickets).map(ticketKey), ...words(pages).map(pageId)]);
        return read(
          ["release", project, version, hidden(labels), ...extra].join("_"),
          "This website only has saved examples, so it can't read other tickets or pages. The full tool can.",
        );
      },

      async "collect-report"({ kind, project, version, ending, incident }) {
        const { today, incident: saved } = index.connection;
        const day = new Date(`${today}T00:00`).toLocaleDateString(undefined, { dateStyle: "long" });
        const [name, otherwise] = {
          week: [`week_${project}_${ending}`, `This website only has the week ending ${day}. The full tool writes any week.`],
          incident: [`incident_${ticketKey(incident)}`, `This website only has one incident, ${saved}. The full tool writes a report for any ticket.`],
          change: [`change_${project}_${version}`, "This website doesn't have that release."],
        }[kind];
        return read(name, otherwise);
      },

      write: ({ audience }) => current.notes[audience],

      draft({ audience }) {
        const url = current.drafts[audience];
        remember(current.notes[audience].title, url);
        return { url };
      },

      watch({ on, project, labels }) {
        memory.write("released", null);
        auto = on ? { project, name: `auto_${project}_${hidden(labels)}`, released: false } : undefined;
        return { on: Boolean(on), can_release: on ? index.can_release[project] : null };
      },

      "release-sample"() {
        auto.released = true;
        const version = index.can_release[auto.project];
        memory.write("released", `${auto.project}-${version}`);
        return { released: version };
      },

      async check() {
        const watching = auto;
        if (!watching?.released) return { found: [] };
        const result = await load(watching.name);
        watching.released = false;
        for (const { notes, created } of result.found) {
          for (const [audience, url] of Object.entries(created)) remember(notes[audience].title, url);
        }
        return result;
      },
    };

    return async (path, data) => questions[path](data);
  })();

  // The sample Confluence lists this visitor's drafts, and the sample Jira shows what they released.

  const drafts = memory.read("drafts", []);
  const list = document.getElementById("drafts");
  if (list && drafts.length) {
    const items = drafts.map(({ id, title }) => {
      const [item, link] = ["li", "a"].map((tag) => document.createElement(tag));
      link.href = `confluence/${encodeURIComponent(id)}.html`;
      link.textContent = title;
      item.append(link);
      return item;
    });
    const ul = document.createElement("ul");
    ul.append(...items);
    list.replaceChildren(ul);
  }

  const released = memory.read("released", null);
  for (const link of released ? document.querySelectorAll("nav a") : []) {
    if (link.getAttribute("href").endsWith(`/${released}.html`)) link.textContent = link.textContent.replace("not released", "released");
  }
}
