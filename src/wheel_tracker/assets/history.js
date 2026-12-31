/* All data comes from the embedded, validated catalog projection. No requests. */
(() => {
  "use strict";
  const node = document.getElementById("history-data");
  if (!node) return;
  const data = JSON.parse(node.textContent);
  const $ = (id) => document.getElementById(id);
  const esc = (value) =>
    String(value ?? "").replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );
  const mb = (n, signed = false) =>
    n == null
      ? "Unavailable"
      : `${signed && n > 0 ? "+" : ""}${(n / 1e6).toFixed(1)} MB`;
  const change = (a, b) => ({
    bytes: a == null || b == null ? null : b - a,
    percent: a == null || b == null || a === 0 ? null : (100 * (b - a)) / a,
  });
  const label = (d) =>
    d.bytes == null
      ? "No adjacent comparable wheel"
      : `${mb(d.bytes, true)}${d.percent == null ? "" : ` (${d.percent > 0 ? "+" : ""}${d.percent.toFixed(1)}%)`}`;
  const index = new Map();
  for (const w of data.files) {
    const key = `${w.series}/${w.version}`;
    if (!index.has(key)) index.set(key, []);
    index.get(key).push(w);
  }
  const seriesById = new Map(data.series.map((s) => [s.id, s]));
  const releasesByVersion = new Map(data.releases.map((r) => [r.version, r]));
  let page = 0,
    currentRows = [];
  const params = new URLSearchParams(location.search);
  for (const id of ["series", "window", "order", "compare"]) {
    const value = params.get(id);
    if (value && Array.from($(id).options).some((o) => o.value === value))
      $(id).value = value;
  }
  for (const id of ["prereleases", "yanked"])
    $(id).checked = params.get(id) === "1";
  function builds(preferred) {
    const values = [
      ...new Set(
        data.files
          .filter((w) => w.series === $("series").value)
          .map((w) => w.build),
      ),
    ].sort();
    const old = preferred ?? $("build").value;
    $("build").innerHTML =
      '<option value="*">Unambiguous only</option>' +
      values
        .map(
          (v) =>
            `<option value="${esc("build:" + v)}">${esc(v || "No build tag")}</option>`,
        )
        .join("");
    if ([...$("build").options].some((o) => o.value === old))
      $("build").value = old;
  }
  builds(params.get("build"));
  function releases() {
    return data.releases.filter(
      (r) =>
        ($("prereleases").checked || !r.prerelease) &&
        ($("yanked").checked || !r.all_yanked),
    );
  }
  function rowsFor(id) {
    const rows = [];
    for (const r of releases()) {
      const choices = (index.get(`${id}/${r.version}`) || []).filter(
        (w) =>
          ($("yanked").checked || !w.yanked) &&
          ($("build").value === "*" || "build:" + w.build === $("build").value),
      );
      const wheel = choices.length === 1 ? choices[0] : null;
      const prev = rows.at(-1);
      const paired = wheel && prev?.wheel && wheel.build === prev.wheel.build;
      rows.push({
        version: r.version,
        wheel,
        choices,
        state: wheel ? "present" : choices.length ? "ambiguous" : "missing",
        previous: paired ? prev.version : null,
        change: paired
          ? change(prev.wheel.size, wheel.size)
          : change(null, null),
      });
    }
    return rows;
  }
  function ordered(rows) {
    if ($("order").value !== "upload") return rows;
    return [...rows].sort((a, b) => {
      const x = releasesByVersion.get(a.version).first_wheel_upload,
        y = releasesByVersion.get(b.version).first_wheel_upload;
      return x && y ? Date.parse(x) - Date.parse(y) : x ? -1 : y ? 1 : 0;
    });
  }
  function selectedPoint(row, target) {
    $(
      target === "volume-chart" ? "volume-detail" : "point-detail",
    ).textContent = row.description;
  }
  function draw(target, lines, title) {
    // Keep SVG text readable on phones instead of scaling a desktop canvas.
    const width = Math.min(960, Math.max(300, $(target).clientWidth)),
      left = 65,
      bottom = 185,
      colors = ["", "secondary-"];
    const values = lines
      .flat()
      .map((r) => r.size)
      .filter((n) => n != null);
    const max = Math.max(1, ...values) * 1.12;
    let html = `<svg viewBox="0 0 ${width} 220" role="group" aria-label="${esc(title)}. Exact values are in the table below.">`;
    for (let i = 0; i < 5; i++) {
      const y = bottom - i * 38;
      html += `<path d="M65 ${y}H${width - 20}" class="gridline"/><text x="55" y="${y + 4}" text-anchor="end">${((max * i) / 4 / 1e6).toFixed(1)}</text>`;
    }
    html += '<text x="8" y="18">MB</text>';
    lines.forEach((rows, li) => {
      let previous = null;
      rows.forEach((r, i) => {
        const x = left + (i * (width - 85)) / Math.max(1, rows.length - 1);
        if (
          li === 0 &&
          (i %
            Math.max(
              1,
              Math.ceil(rows.length / Math.max(3, Math.floor(width / 120))),
            ) ===
            0 ||
            i === rows.length - 1)
        )
          html += `<text x="${x}" y="211" text-anchor="middle">${esc(r.version)}</text>`;
        if (r.size == null) {
          previous = null;
          return;
        }
        const y = bottom - (r.size / max) * 152;
        if (previous && r.connect)
          html += `<path d="M${previous.x} ${previous.y}L${x} ${y}" class="series-line ${colors[li] || ""}line"/>`;
        html += `<circle class="${colors[li] || ""}point" cx="${x}" cy="${y}" r="5" tabindex="0" role="button" aria-label="${esc(r.description)}" data-line="${li}" data-point="${i}"><title>${esc(r.description)}</title></circle>`;
        previous = { x, y };
      });
    });
    $(target).innerHTML = html + "</svg>";
    for (const circle of $(target).querySelectorAll("circle")) {
      const row =
        lines[Number(circle.dataset.line)][Number(circle.dataset.point)];
      for (const event of ["focus", "click"])
        circle.addEventListener(event, () => selectedPoint(row, target));
      circle.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          selectedPoint(row, target);
        }
      });
    }
  }
  function plotRows(rows, order) {
    return order.map((v, i) => {
      const r = rows.find((x) => x.version === v);
      const w = r?.wheel;
      return {
        version: v,
        size: w?.size ?? null,
        connect: i > 0 && r?.previous === order[i - 1],
        description: w
          ? `${v}: ${w.size == null ? "Unknown size" : w.size.toLocaleString() + " bytes"} · ${w.filename} · uploaded ${w.uploaded || "unknown"}`
          : `${v}: no unambiguous wheel`,
      };
    });
  }
  function history(rows) {
    let visible = ordered(rows);
    if ($("window").value === "recent") visible = visible.slice(-12);
    const order = visible.map((r) => r.version);
    $("recent-highlights").innerHTML = [
      ["Largest increase", true],
      ["Largest decrease", false],
    ]
      .map(([title, positive]) => {
        const candidates = visible
          .filter(
            (r) =>
              r.change.bytes != null &&
              (positive ? r.change.bytes > 0 : r.change.bytes < 0),
          )
          .sort((a, b) =>
            positive
              ? b.change.bytes - a.change.bytes
              : a.change.bytes - b.change.bytes,
          );
        const r = candidates[0];
        return `<span><strong>${title} in this window:</strong> ${r ? esc(r.previous + " → " + r.version + " · " + label(r.change)) : "None"}</span>`;
      })
      .join("");
    const lines = [plotRows(rows, order)];
    if ($("compare").value && $("compare").value !== $("series").value)
      lines.push(plotRows(rowsFor($("compare").value), order));
    draw("history-chart", lines, "Wheel download size");
    const extra = seriesById.get($("compare").value);
    $("window-note").textContent =
      `${$("window").value === "recent" ? "Last 12" : "All"} filtered releases, ordered by ${$("order").value === "upload" ? "first listed wheel upload (unknown dates last)" : "PEP 440 version"}. ${visible.filter((r) => r.wheel).length} of ${visible.length} releases have an unambiguous wheel; missing wheels are gaps.${extra ? " Dashed: " + extra.label + "." : ""}`;
    $("history-table").tBodies[0].innerHTML = visible
      .map(
        (r) =>
          `<tr id="release-${esc(r.version)}"><th scope="row">${esc(r.version)}</th><td>${r.wheel ? mb(r.wheel.size) : "—"}</td><td>${esc(label(r.change))}</td><td>${r.wheel ? `<code>${esc(r.wheel.filename)}</code>` : r.state === "ambiguous" ? `Ambiguous: choose a build tag (${r.choices.map((w) => esc(w.build || "none")).join(", ")})` : "Missing"}</td></tr>`,
      )
      .join("");
    const choices = rows
      .filter((r) => r.wheel)
      .map(
        (r) => `<option value="${esc(r.version)}">${esc(r.version)}</option>`,
      )
      .join("");
    $("from").innerHTML = choices;
    $("to").innerHTML = choices;
    $("from").selectedIndex = Math.max(0, $("from").options.length - 2);
    $("to").selectedIndex = $("to").options.length - 1;
    $("pair-result").textContent = "";
  }
  function findings(rows) {
    for (const [id, positive] of [
      ["increases", true],
      ["decreases", false],
    ]) {
      const choices = rows
        .filter(
          (r) =>
            r.change.bytes != null &&
            (positive ? r.change.bytes > 0 : r.change.bytes < 0),
        )
        .sort((a, b) =>
          positive
            ? b.change.bytes - a.change.bytes
            : a.change.bytes - b.change.bytes,
        )
        .slice(0, 5);
      $(id).innerHTML = choices.length
        ? choices
            .map(
              (r) =>
                `<li><a href="#release-${esc(r.version)}" data-release="${esc(r.version)}">${esc(r.previous)} → ${esc(r.version)}</a><strong>${esc(label(r.change))}</strong><small>Metadata only · contents not collected</small></li>`,
            )
            .join("")
        : `<li>No comparable ${id}.</li>`;
      for (const a of $(id).querySelectorAll("a"))
        a.addEventListener("click", () => {
          $("window").value = "all";
          history(currentRows);
          $("history-table").closest("details").open = true;
          save();
        });
    }
    $("rank-note").textContent =
      "Unambiguous consecutive releases in this exact series, across the filtered history. Metadata establishes size changes, not their cause.";
  }
  function matrix() {
    const release = $("matrix-release").value;
    const groups = data.series
      .map((s) => ({ s, w: index.get(`${s.id}/${release}`) || [] }))
      .filter((r) => r.w.length);
    $("matrix-table").caption.textContent = `Release ${release} wheel matrix`;
    $("matrix-table").tBodies[0].innerHTML = groups
      .map(
        ({ s, w }) =>
          `<tr><th scope="row">${esc(s.fields.interpreter.join(", "))} / ${esc(s.fields.abi.join(", "))}</th><td>${esc(s.fields.platform.join(", "))}</td><td>${w.length}</td><td>${esc([...new Set(w.map((f) => f.build || "none"))].sort().join(", "))}</td></tr>`,
      )
      .join("");
  }
  function accounting(a, b) {
    const result = { matched: 0, added: 0, removed: 0, unresolved: 0 };
    for (const s of data.series) {
      const old = index.get(`${s.id}/${a}`) || [],
        newer = index.get(`${s.id}/${b}`) || [];
      if (!old.length && !newer.length) continue;
      const kind = !old.length
        ? "added"
        : !newer.length
          ? "removed"
          : old.length === 1 &&
              newer.length === 1 &&
              old[0].build === newer[0].build
            ? "matched"
            : "unresolved";
      if ([...old, ...newer].some((w) => w.size == null)) result[kind] = null;
      else if (result[kind] != null)
        result[kind] +=
          newer.reduce((n, w) => n + w.size, 0) -
          old.reduce((n, w) => n + w.size, 0);
    }
    return result;
  }
  function volume() {
    const rows = releases();
    let visible = ordered(rows);
    if ($("window").value === "recent") visible = visible.slice(-12);
    draw(
      "volume-chart",
      [
        visible.map((r) => ({
          version: r.version,
          size: r.bytes,
          connect: true,
          description: `${r.version}: ${r.count} listed wheel files · ${r.bytes == null ? "Unknown total" : r.bytes.toLocaleString() + " bytes in total"}`,
        })),
      ],
      "All listed wheels, summed release bytes",
    );
    $("volume-table").tBodies[0].innerHTML = [...rows]
      .reverse()
      .map((r) => {
        const i = rows.indexOf(r),
          d = i ? accounting(rows[i - 1].version, r.version) : null;
        return `<tr><th scope="row">${esc(r.version)}</th><td>${r.count}</td><td>${mb(r.bytes)}</td>${["matched", "added", "removed", "unresolved"].map((k) => `<td>${d ? mb(d[k], true) : "—"}</td>`).join("")}</tr>`;
      })
      .join("");
  }
  function fileTable() {
    const query = $("file-search").value.toLocaleLowerCase();
    let rows = data.files.filter((w) =>
      (
        w.filename +
        " " +
        (w.parse_error || "") +
        " " +
        (w.yanked ? "yanked" : "")
      )
        .toLocaleLowerCase()
        .includes(query),
    );
    const order = $("file-order").value;
    const ranks = new Map(data.releases.map((r, i) => [r.version, i]));
    rows.sort((a, b) =>
      order === "size"
        ? (b.size ?? -1) - (a.size ?? -1)
        : order === "upload"
          ? (b.uploaded ? Date.parse(b.uploaded) : -Infinity) -
            (a.uploaded ? Date.parse(a.uploaded) : -Infinity)
          : (ranks.get(b.version) ?? -1) - (ranks.get(a.version) ?? -1) ||
            a.filename.localeCompare(b.filename),
    );
    const start = page * 100;
    $("files-table").tBodies[0].innerHTML = rows
      .slice(start, start + 100)
      .map(
        (w) =>
          `<tr><td><a href="${esc(w.url)}"><code>${esc(w.filename)}</code></a>${w.parse_error ? `<small>${esc(w.parse_error)}</small>` : ""}</td><td>${w.size == null ? "Unknown" : w.size.toLocaleString()}</td><td>${esc(w.uploaded || "Unknown")}</td><td>${w.parse_error ? "Unparsed" : w.yanked ? "Yanked" + (w.yank_reason ? ": " + esc(w.yank_reason) : "") : "Listed"}</td></tr>`,
      )
      .join("");
    $("file-count").textContent = rows.length
      ? `${start + 1}–${Math.min(start + 100, rows.length)} of ${rows.length.toLocaleString()} matching files`
      : "No matching files";
    $("file-prev").disabled = page === 0;
    $("file-next").disabled = start + 100 >= rows.length;
  }
  function save() {
    const url = new URL(location.href);
    for (const id of ["series", "build", "window", "order", "compare"]) {
      if ($(id).value) url.searchParams.set(id, $(id).value);
      else url.searchParams.delete(id);
    }
    for (const id of ["prereleases", "yanked"]) {
      if ($(id).checked) url.searchParams.set(id, "1");
      else url.searchParams.delete(id);
    }
    try {
      window.history.replaceState(null, "", url);
    } catch (_) {
      /* file:// browsers may disallow history updates. */
    }
  }
  function update() {
    const selected = seriesById.get($("series").value);
    if (!selected) return;
    currentRows = rowsFor(selected.id);
    $("series-caption").textContent = selected.label;
    $("exact-tags").textContent = selected.tags.join("\n");
    const latest = [...currentRows].reverse().find((r) => r.wheel);
    const release = latest ? releasesByVersion.get(latest.version) : null;
    $("summary-cards").innerHTML =
      `<article><p>Selected wheel download</p><strong>${latest ? mb(latest.wheel.size) : "Unavailable"}</strong><small>Release ${esc(latest?.version || "unavailable")} · excluding dependencies</small></article><article><p>Change from previous comparable release</p><strong>${latest ? esc(label(latest.change)) : "Unavailable"}</strong><small>${latest?.previous ? esc(latest.previous + " → " + latest.version) : "An adjacent unambiguous pair is required"}</small></article><article><p>All listed wheels in this release</p><strong>${release?.count ?? "—"} <span>files</span></strong><small>Release ${esc(latest?.version || "unavailable")} · one file counted once</small></article>`;
    $("point-detail").textContent =
      currentRows.at(-1)?.state === "ambiguous"
        ? "The latest release has multiple matching builds. Choose a build tag; no file is selected silently."
        : "Focus or select a point for the exact filename, upload date and byte count.";
    history(currentRows);
    findings(currentRows);
    volume();
    $("matrix-release").innerHTML = [...releases()]
      .reverse()
      .map(
        (r) => `<option value="${esc(r.version)}">${esc(r.version)}</option>`,
      )
      .join("");
    if (latest) $("matrix-release").value = latest.version;
    matrix();
    save();
  }
  $("compare-pair").addEventListener("click", () => {
    const a = currentRows.findIndex((r) => r.version === $("from").value),
      b = currentRows.findIndex((r) => r.version === $("to").value);
    if (a < 0 || b <= a) {
      $("pair-result").textContent =
        "Choose two releases in increasing version order.";
      return;
    }
    const x = currentRows[a].wheel,
      y = currentRows[b].wheel;
    if (x.build !== y.build) {
      $("pair-result").textContent =
        "Build tags differ; select a common build tag.";
      return;
    }
    $("pair-result").textContent =
      `${currentRows[a].version} → ${currentRows[b].version}: ${label(change(x.size, y.size))}. ${b !== a + 1 ? "Warning: this comparison crosses missing or intervening releases. " : ""}Metadata only; contents not collected.`;
  });
  for (const id of [
    "series",
    "build",
    "window",
    "order",
    "compare",
    "prereleases",
    "yanked",
  ])
    $(id).addEventListener("change", () => {
      if (id === "series") builds("*");
      update();
    });
  $("matrix-release").addEventListener("change", matrix);
  function filterSeries() {
    const os = $("os-filter").value,
      query = $("arch-filter").value.toLowerCase();
    for (const option of $("series").options) {
      const s = seriesById.get(option.value);
      option.hidden =
        (os && !s.fields.os.includes(os)) ||
        (query &&
          !(s.label + " " + s.tags.join(" ")).toLowerCase().includes(query));
    }
  }
  $("os-filter").addEventListener("change", filterSeries);
  $("arch-filter").addEventListener("input", filterSeries);
  $("file-search").addEventListener("input", () => {
    page = 0;
    fileTable();
  });
  $("file-order").addEventListener("change", () => {
    page = 0;
    fileTable();
  });
  $("file-prev").addEventListener("click", () => {
    page--;
    fileTable();
  });
  $("file-next").addEventListener("click", () => {
    page++;
    fileTable();
  });
  // Reveal controls only after the data and handlers are available; the initial
  // server-rendered summary and tables remain useful without JavaScript.
  for (const el of document.querySelectorAll(".js-only")) el.hidden = false;
  update();
  fileTable();
})();
