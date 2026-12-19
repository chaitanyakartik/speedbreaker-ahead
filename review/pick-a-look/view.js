/* decisions: one card per item; chaitu picks one of meta.options (+ an optional note) per item, then Submit to Claude
   (POST → <sheet folder>/answers.json; the chat waits on it with `reviewer.py wait <sheet>`). Copy / Export are fallbacks.
   Answers live in this browser until submitted. Shape: build.py docstring. First used: ops-cleanup-1120 (2026-11-20). */
export default function (kit, d) {
  const items = d.items, m = d.meta || {}, OPT = m.options || {yes: "Yes", no: "No"};
  const A = kit.verdicts("answer"), N = kit.verdicts("note"), unit = m.unit || "items";
  const groups = [...new Set(items.map(r => r.group).filter(Boolean))];
  const VIEWS = {todo: "Not answered", all: `All (${items.length})`, answered: "Answered", ...(m.views || {})};
  const S = kit.state({view: m.defaultView || "all", g: "", q: ""});
  kit.page({kicker: m.kicker || `Sheet · decisions · ${items.length} ${unit} · built ${m.built || ""}`, title: d.title,
    deck: (m.deck || d.subtitle || "") + " Then press Submit to Claude (or Copy answers and paste into the chat).",
    extra: `<div id="stats"></div><div class="actions"><button class="chip" id="submit" aria-pressed="true">Submit to Claude</button>
      <button class="chip" id="copy">Copy answers</button><button class="chip" id="export">Export JSON</button></div>
      <textarea id="out" class="mono" rows="6" readonly hidden></textarea>`});
  kit.toolbar([
    kit.chips("views", "Show", VIEWS, v => v === S.view, true),
    groups.length > 1 && kit.select("g", m.groupLabel || "Group", [["", "All"], ...groups], S.g),
    kit.search("q", "Find", S.q, "id or text"),
  ]);
  // a custom view key in meta.views filters on item.flags (e.g. {idle: "Idle ≥7 d"} keeps items whose flags include "idle")
  const keep = r => ({todo: !A.get(r.id), all: true, answered: !!A.get(r.id)})[S.view] ?? (r.flags || []).includes(S.view);
  function render() {
    const q = S.q.toLowerCase();
    const shown = items.filter(r => keep(r) && (!S.g || r.group === S.g)
      && (!q || JSON.stringify([r.id, r.title, r.fields]).toLowerCase().includes(q)))
      .sort((a, b) => (a.rank ?? 0) - (b.rank ?? 0));
    kit.pressed("views", v => v === S.view); kit.count(shown.length, items.length, unit);
    if (COLS) {  // table layout: a header row, then one row per item
      document.getElementById("body").style.setProperty("--ncols", COLS.length);
      document.getElementById("body").innerHTML = `<div class="drow dhead">${["Item", ...COLS.map(c => c[1]), "Your answer"]
        .map(h => `<span class="label">${kit.esc(h)}</span>`).join("")}</div><div id="rows"></div>`;
      kit.list(shown, row, {into: "#rows", chunk: 40});
    } else kit.list(shown, card, {chunk: 20});
    const saved = items.filter(r => A.get(r.id)).length;
    if (S.view === "todo" && saved) document.getElementById("body").insertAdjacentHTML("afterbegin",
      `<p class="muted small">${saved} answered so far: saved, and hidden in this view. <a href="#" id="showall">Show all</a></p>`);
    stats(); S.save();
  }
  // another tab (or the disk copy) changed an answer: update the cards in place, no re-render, no scroll jump
  const sync = () => { document.querySelectorAll("#body .dcard[data-id]").forEach(c => {
    const v = A.get(c.dataset.id);
    c.classList.remove(...[...c.classList].filter(x => x.startsWith("a-"))); if (v) c.classList.add("a-" + v);
    c.querySelectorAll("[data-a]").forEach(b => b.setAttribute("aria-pressed", b.dataset.a === v));
    const n = c.querySelector(".note"); if (n && document.activeElement !== n) n.value = N.get(c.dataset.id) || "";
  }); stats(); };
  A.onChange(sync); N.onChange(sync);
  // meta.columns = [[key, label], …] switches to a table: item.cols[key] per cell (plain words, not paths)
  const COLS = m.columns;
  const answer = r => `<div class="ans">${Object.entries(OPT).map(([k, t]) =>
      `<button class="chip" data-a="${k}" aria-pressed="${A.get(r.id) === k}">${kit.esc(t)}</button>`).join("")}
      <input class="note" placeholder="note" value="${kit.esc(N.get(r.id) || "")}"></div>`;
  const row = r => `<div class="drow dcard ${A.get(r.id) ? "a-" + A.get(r.id) : ""}" data-id="${kit.esc(r.id)}">
    <div><strong>${kit.esc(r.title || r.id)}</strong>${r.sub ? `<div class="muted small">${kit.esc(r.sub)}</div>` : ""}${kit.badge(r.tag)}</div>
    ${COLS.map(([k, l]) => `<div data-l="${kit.esc(l)}">${kit.esc((r.cols || {})[k] || "")}</div>`).join("")}${answer(r)}</div>`;
  const card = r => `<article class="dcard ${A.get(r.id) ? "a-" + A.get(r.id) : ""}" data-id="${kit.esc(r.id)}">
    <header><strong>${kit.esc(r.title || r.id)}</strong>${kit.badge(r.tag)}${r.sub ? `<span class="muted">${kit.esc(r.sub)}</span>` : ""}</header>
    ${r.shots ? `<div class="shots">${r.shots.map(([src, cap]) => `<figure><a href="${kit.url(src)}" target="_blank"><img loading="lazy" src="${kit.url(src)}" alt="${kit.esc(cap)}"></a><figcaption>${kit.esc(cap)}</figcaption></figure>`).join("")}</div>` : ""}
    ${(r.fields || []).filter(f => f[1]).map(([l, v, o]) => `<div class="kv"><span class="label">${kit.esc(l)}</span>${kit.text(v, o || {lines: 3})}</div>`).join("")}
    <div class="ans">${Object.entries(OPT).map(([k, t]) =>
      `<button class="chip" data-a="${k}" aria-pressed="${A.get(r.id) === k}">${kit.esc(t)}</button>`).join("")}
      <input class="note" placeholder="note (optional)" value="${kit.esc(N.get(r.id) || "")}"></div></article>`;
  const byOpt = () => Object.fromEntries(Object.keys(OPT).map(k => [k, items.filter(r => A.get(r.id) === k).map(r => r.id)]));
  const notes = () => Object.fromEntries(items.filter(r => N.get(r.id)).map(r => [r.id, N.get(r.id)]));
  function stats() {
    const b = byOpt();
    document.getElementById("stats").innerHTML = kit.stats([...Object.entries(OPT).map(([k, t]) => [t, b[k].length]),
      ["left to answer", `${items.filter(r => !A.get(r.id)).length} of ${items.length}`]]);
  }
  function text() {
    const b = byOpt(), n = notes();
    return [`${kit.esc(d.title)} answers (${new Date().toISOString().slice(0, 16)})`,
      ...Object.entries(OPT).map(([k, t]) => `${t.toUpperCase()} (${b[k].length}): ${b[k].join(", ") || "-"}`),
      ...(Object.keys(n).length ? ["NOTES:", ...Object.entries(n).map(([id, v]) => `- ${id}: ${v}`)] : [])].join("\n");
  }
  kit.on({
    click: {
      "[data-a]": el => {
        const c = el.closest(".dcard"), v = A.toggle(c.dataset.id, el.dataset.a);
        c.classList.remove(...[...c.classList].filter(x => x.startsWith("a-"))); if (v) c.classList.add("a-" + v);
        c.querySelectorAll("[data-a]").forEach(b => b.setAttribute("aria-pressed", b.dataset.a === v)); stats();
      },
      "#views .chip": el => { S.view = el.dataset.v; render(); },
      "#showall": (el, e) => { e.preventDefault(); S.view = "all"; render(); },
      "#submit": el => kit.submit({text: text(), answers: byOpt(), notes: notes(),
        unanswered: items.filter(r => !A.get(r.id)).map(r => r.id)})
        .then(() => { el.textContent = "Submitted ✓ (Claude has it)"; }, () => { el.textContent = "Submit failed: use Copy"; }),
      "#copy": el => {
        const t = text(), out = document.getElementById("out"); out.value = t; out.hidden = false;
        navigator.clipboard?.writeText(t).then(() => { el.textContent = "Copied ✓"; }, () => { out.select(); el.textContent = "Select + copy below"; });
      },
      "#export": () => A.download(items.map(r => ({id: r.id, note: N.get(r.id) || ""}))),
    },
    change: {"#g": el => { S.g = el.value; render(); }},
    input: {"#q": el => { S.q = el.value; render(); }, ".note": el => N.set(el.closest(".dcard").dataset.id, el.value.trim())},
  });
  render();
}
