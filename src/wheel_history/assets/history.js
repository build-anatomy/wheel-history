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
  const pointPrompt =
    "Focus or select a point for its platform, filename, upload date and byte count.";
  const rangeLabel = (s) =>
    s.minimum == null
      ? "Unknown"
      : `${(s.minimum / 1e6).toFixed(1)}–${(s.maximum / 1e6).toFixed(1)} MB`;
  function sizeSpread(files) {
    const known = files.filter((w) => w.size != null).map((w) => w.size);
    const minimum = known.length ? Math.min(...known) : null;
    const maximum = known.length ? Math.max(...known) : null;
    return {
      minimum,
      maximum,
      known: known.length,
      count: files.length,
      // Match the producer's integer-byte comparison, before display rounding.
      flagged:
        known.length > 1 &&
        maximum * 100 > minimum * (100 + data.spread_threshold_percent),
    };
  }
  function spreadSummary(s) {
    const range = !s.known
      ? "Wheel sizes unavailable."
      : s.known < s.count
        ? `Known sizes: ${rangeLabel(s)}.`
        : `${rangeLabel(s)} across ${s.count} wheels.`;
    return (
      range +
      (s.known < s.count
        ? ` Sizes known for ${s.known} of ${s.count} wheels.`
        : "")
    );
  }
  function rangeCardNote(s) {
    return (
      (s.flagged
        ? `<small class="size-range-note">${s.known < s.count ? "Known wheel sizes" : "Available wheels"}: ${rangeLabel(s)}</small>`
        : "") +
      (s.known < s.count
        ? `<small>Sizes known for ${s.known} of ${s.count} wheels.</small>`
        : "")
    );
  }
  const change = (a, b) => ({
    bytes: a == null || b == null ? null : b - a,
    percent: a == null || b == null || a === 0 ? null : (100 * (b - a)) / a,
  });
  const label = (d) =>
    d.bytes == null
      ? "No adjacent comparable wheel"
      : `${mb(d.bytes, true)}${d.percent == null ? "" : ` (${d.percent > 0 ? "+" : ""}${d.percent.toFixed(1)}%)`}`;
  const index = new Map();
  const matchIndex = new Map();
  const matchKeys = new Set();
  for (const w of data.files) {
    const key = `${w.series}/${w.version}`;
    if (!index.has(key)) index.set(key, []);
    index.get(key).push(w);
    const match = `${w.match_key}/${w.version}`;
    if (!matchIndex.has(match)) matchIndex.set(match, []);
    matchIndex.get(match).push(w);
    if (w.series) matchKeys.add(w.match_key);
  }

  const seriesById = new Map(data.series.map((s) => [s.id, s]));
  const releasesByVersion = new Map(data.releases.map((r) => [r.version, r]));
  const releaseRank = new Map(data.releases.map((r, i) => [r.version, i]));
  const checkboxes = [...document.querySelectorAll(".platform-choice")];
  const currentCheckboxes = checkboxes.filter(
    (b) => b.dataset.current === "true",
  );
  const palette = [
    "#2459ce",
    "#126f63",
    "#9b3c18",
    "#7845a5",
    "#9a326b",
    "#41691e",
    "#66561b",
    "#26707e",
  ];
  const patterns = ["", "7 4", "2 3", "9 3 2 3"];
  const styles = new Map(
    data.series.map((s, i) => [
      s.id,
      {
        color: palette[i % palette.length],
        dash: patterns[Math.floor(i / palette.length) % patterns.length],
      },
    ]),
  );
  let page = 0,
    currentRows = [],
    activeReleases = [],
    visibleReleases = [],
    familyRows = new Map();
  const params = new URLSearchParams(location.search);
  for (const id of ["window", "prereleases", "yanked"]) {
    if (id === "window") {
      if ([...$(id).options].some((o) => o.value === params.get(id)))
        $(id).value = params.get(id);
    } else $(id).checked = params.get(id) === "1";
  }
  // Map older links to the merged CPython series; a fresh page uses all three
  // producer-selected OS defaults. Explicit empty selections remain empty.
  const seriesId = (id) => data.series_aliases[id] || id;
  const requested = (
    params.has("platforms")
      ? params.get("platforms").split(",")
      : params.has("series") || params.has("compare")
        ? [params.get("series"), params.get("compare")]
        : data.default_platforms
  ).map(seriesId);
  if (
    params.get("platforms") === "" ||
    requested.some((id) => seriesById.has(id))
  )
    for (const box of checkboxes) box.checked = requested.includes(box.value);
  let activeSeries = seriesId(params.get("series")) || data.default;
  let selectedRelease = params.get("release");
  let desiredStart = params.get("start"),
    desiredEnd = params.get("end");

  function releases() {
    // The producer already sorted and normalized these versions with PEP 440.
    return data.releases.filter(
      (r) =>
        ($("prereleases").checked || !r.prerelease) &&
        ($("yanked").checked || !r.all_yanked),
    );
  }
  function selectedIds() {
    return checkboxes.filter((b) => b.checked).map((b) => b.value);
  }
  function rowsFor(id) {
    const rows = [];
    for (const r of activeReleases) {
      const available = (index.get(`${id}/${r.version}`) || []).filter(
        (w) => $("yanked").checked || !w.yanked,
      );
      // A single producer-defined ordinal handles oldest Python, tag ties and
      // highest build tag, identically in initial HTML and interactive views.
      const wheel = available.reduce(
        (best, w) =>
          !best || w.selection_rank < best.selection_rank ? w : best,
        null,
      );
      const prev = rows.at(-1),
        paired = wheel && prev?.wheel;
      rows.push({
        version: r.version,
        wheel,
        state: wheel ? "present" : "missing",
        spread: sizeSpread(available),
        variants: available,
        previous: paired ? prev.version : null,
        change: paired
          ? change(prev.wheel.size, wheel.size)
          : change(null, null),
      });
    }
    return rows;
  }
  function syncRange() {
    const options = activeReleases
      .map(
        (r) => `<option value="${esc(r.version)}">${esc(r.version)}</option>`,
      )
      .join("");
    const previousStart = desiredStart ?? $("range-start").value,
      previousEnd = desiredEnd ?? $("range-end").value;
    desiredStart = desiredEnd = null;
    $("range-start").innerHTML = options;
    $("range-end").innerHTML = options;
    if (!activeReleases.length) {
      visibleReleases = [];
      return;
    }
    let start = 0,
      end = activeReleases.length - 1;
    if ($("window").value === "custom") {
      // If a filter removes a boundary, keep the closest release inside it.
      const lo = releaseRank.get(previousStart),
        hi = releaseRank.get(previousEnd);
      if (lo != null) {
        const found = activeReleases.findIndex(
          (r) => releaseRank.get(r.version) >= lo,
        );
        start = found < 0 ? end : found;
      }
      if (hi != null) {
        const found = activeReleases.findLastIndex(
          (r) => releaseRank.get(r.version) <= hi,
        );
        end = found < 0 ? 0 : found;
      }
      if (start > end) [start, end] = [end, start];
    } else if ($("window").value !== "all")
      start = Math.max(
        0,
        activeReleases.length -
          Number($("window").value === "recent" ? 12 : $("window").value),
      );
    $("range-start").selectedIndex = start;
    $("range-end").selectedIndex = end;
    visibleReleases = activeReleases.slice(start, end + 1);
  }
  function axisBounds(values) {
    const known = values.filter((v) => v != null);
    if (!known.length) return { lower: 0, upper: 1e6, step: 250000 };
    const low = Math.min(...known),
      high = Math.max(...known),
      span = high - low || Math.max(high * 0.1, 1);
    const rough = span / 4,
      power = 10 ** Math.floor(Math.log10(rough));
    const step = [1, 2, 2.5, 5, 10].find((n) => n >= rough / power) * power;
    let lower = Math.floor(low / step) * step,
      upper = Math.ceil(high / step) * step;
    if (lower === upper) {
      lower = Math.max(0, lower - step);
      upper += step;
    }
    return { lower, upper, step };
  }
  function draw(target, lines, title, bounds) {
    const width = Math.min(960, Math.max(300, $(target).clientWidth)),
      left = 65,
      bottom = 185;
    const { lower, upper, step } = bounds;
    const decimals = Math.max(1, -Math.floor(Math.log10(step / 1e6)));
    let html = `<svg viewBox="0 0 ${width} 220" role="group" aria-label="${esc(title)}. Exact values are available by focusing points and in the table below." data-y-min="${lower}" data-y-max="${upper}">`;
    for (let i = 0; i <= Math.round((upper - lower) / step); i++) {
      const value = lower + i * step,
        y = bottom - ((value - lower) / (upper - lower)) * 152;
      html += `<path d="M65 ${y}H${width - 20}" class="gridline"/><text x="55" y="${y + 4}" text-anchor="end">${(value / 1e6).toFixed(decimals)}</text>`;
    }
    html += '<text x="8" y="18">MB</text>';
    // Version ticks are independent of platform selection, including no selection.
    visibleReleases.forEach((r, i) => {
      if (
        i %
          Math.max(
            1,
            Math.ceil(
              visibleReleases.length / Math.max(3, Math.floor(width / 120)),
            ),
          ) ===
          0 ||
        i === visibleReleases.length - 1
      )
        html += `<text x="${left + (i * (width - 85)) / Math.max(1, visibleReleases.length - 1)}" y="211" text-anchor="middle">${esc(r.version)}</text>`;
    });
    lines.forEach((line, li) => {
      let previous = null;
      const style = styles.get(line.id) || { color: "#2459ce", dash: "" };
      line.rows.forEach((r, i) => {
        const hasRange = r.spread?.flagged;
        if (r.size == null && !hasRange) {
          previous = null;
          return;
        }
        const x = left + (i * (width - 85)) / Math.max(1, line.rows.length - 1);
        const yFor = (value) =>
          bottom - ((value - lower) / (upper - lower)) * 152;
        const y = r.size == null ? null : yFor(r.size);
        if (previous && r.connect && y != null)
          html += `<path d="M${previous.x} ${previous.y}L${x} ${y}" class="series-line" style="stroke:${style.color};stroke-dasharray:${style.dash}"/>`;
        // One keyboard target contains both the representative and its range.
        // A missing representative size has a range only, never a dot at zero.
        html += `<g class="chart-point" tabindex="0" role="button" aria-label="${esc(r.description)}" data-line="${li}" data-point="${i}" data-version="${esc(r.version)}" data-spread="${!!hasRange}"><title>${esc(r.description)}</title>`;
        if (hasRange) {
          const lo = yFor(r.spread.minimum),
            hi = yFor(r.spread.maximum);
          html += `<path class="wheel-range" aria-hidden="true" style="stroke:${style.color}" d="M${x} ${lo}V${hi}M${x - 5} ${lo}H${x + 5}M${x - 5} ${hi}H${x + 5}"/>`;
        }
        if (y != null)
          html += `<circle cx="${x}" cy="${y}" r="4" aria-hidden="true" style="fill:${style.color}"/>`;
        html += "</g>";
        previous = y == null ? null : { x, y };
      });
    });
    $(target).innerHTML = html + "</svg>";
    for (const point of $(target).querySelectorAll(".chart-point")) {
      const line = lines[Number(point.dataset.line)],
        row = line.rows[Number(point.dataset.point)];
      const show = () => {
        if (target === "history-chart") selectSeries(line.id, row.version);
        $(
          target === "volume-chart" ? "volume-detail" : "point-detail",
        ).textContent = row.description;
      };
      for (const event of ["focus", "click"])
        point.addEventListener(event, show);
      point.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          show();
        }
      });
    }
  }
  function plotRows(id) {
    const byVersion = new Map(
      (familyRows.get(id) || []).map((r) => [r.version, r]),
    );
    return visibleReleases.map((v, i) => {
      const r = byVersion.get(v.version),
        w = r?.wheel;
      return {
        version: v.version,
        size: w?.size ?? null,
        connect: i > 0 && r?.previous === visibleReleases[i - 1].version,
        spread: r?.spread,
        description: w
          ? `${seriesById.get(id).label} · ${v.version}: ${w.size == null ? "Unknown size" : w.size.toLocaleString() + " bytes"} · ${w.filename} · uploaded ${w.uploaded?.slice(0, 10) || "unknown"}${r.spread.flagged ? " · Wheel sizes vary: " + spreadSummary(r.spread) : r.spread.known < r.spread.count ? " · " + spreadSummary(r.spread) : ""}`
          : `${v.version}: no wheel`,
      };
    });
  }
  function history() {
    const ids = selectedIds(),
      versions = new Set(visibleReleases.map((r) => r.version));
    // Include all platform files in this window, not only checked curves. A
    // checkbox must not make an unchanged curve appear to grow or shrink.
    const scale = axisBounds(
      data.files
        .filter(
          (w) =>
            w.series &&
            versions.has(w.version) &&
            ($("yanked").checked || !w.yanked),
        )
        .map((w) => w.size),
    );
    draw(
      "history-chart",
      ids.map((id) => ({ id, rows: plotRows(id) })),
      "Wheel download size",
      scale,
    );
    $("chart-legend").innerHTML = ids
      .map((id) => {
        const style = styles.get(id);
        return `<button type="button" data-series="${id}" aria-pressed="${id === activeSeries}"><svg viewBox="0 0 32 10" aria-hidden="true"><path d="M0 5H32" style="stroke:${style.color};stroke-width:3;stroke-dasharray:${style.dash}"/></svg>${esc(seriesById.get(id).label.replaceAll(" · CPython", ""))}</button>`;
      })
      .join("");
    for (const button of $("chart-legend").querySelectorAll("button"))
      button.addEventListener("click", () =>
        selectSeries(button.dataset.series),
      );
    $("range-key").hidden = !ids.some((id) =>
      familyRows
        .get(id)
        .some((r) => versions.has(r.version) && r.spread.flagged),
    );
    $("window-note").textContent =
      `${visibleReleases.length} releases in PEP 440 order. Missing wheels are gaps.`;
    $("point-detail").textContent = ids.length
      ? pointPrompt
      : "Select a platform to plot its wheel history.";
  }
  function detailTable() {
    const visible = currentRows;
    $("history-table").caption.textContent =
      `${seriesById.get(activeSeries)?.label || "No platform selected"} · representative wheels`;
    $("history-table").tBodies[0].innerHTML = visible
      .map(
        (r) =>
          `<tr id="release-${esc(r.version)}"><th scope="row">${esc(r.version)}</th><td>${r.wheel ? mb(r.wheel.size) : "—"}${rangeCardNote(r.spread)}</td><td>${esc(label(r.change))}</td><td>${r.wheel ? `<code>${esc(r.wheel.filename)}</code>` : "Missing"}</td></tr>`,
      )
      .join("");
    const choices = visible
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
    findings(visible);
  }
  function contentComparison(from, to) {
    const old = currentRows.find((r) => r.version === from)?.wheel;
    const newer = currentRows.find((r) => r.version === to)?.wheel;
    return (data.contents || []).find(
      (c) =>
        c.series === activeSeries &&
        c.baseline === from &&
        c.candidate === to &&
        c.filenames[0] === old?.filename &&
        c.filenames[1] === newer?.filename &&
        c.hashes[0] === old?.sha256 &&
        c.hashes[1] === newer?.sha256,
    );
  }
  function contentAnchor(from, to) {
    const comparison = contentComparison(from, to);
    return comparison
      ? `<a href="${esc(comparison.href)}">Explore file changes →</a>`
      : "Metadata only · contents not collected";
  }
  function findings(rows) {
    const winners = [];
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
                `<li><a href="#release-${esc(r.version)}">${esc(r.previous)} → ${esc(r.version)}</a><strong>${esc(label(r.change))}</strong><small>${contentAnchor(r.previous, r.version)}</small></li>`,
            )
            .join("")
        : `<li>No comparable ${id}.</li>`;
      for (const a of $(id).querySelectorAll("a"))
        a.addEventListener("click", () => {
          $("history-table").closest("details").open = true;
        });
      const r = choices[0];
      winners.push(
        `<span><strong>Largest ${positive ? "increase" : "decrease"} for selected platform:</strong> ${r ? esc(r.previous + " → " + r.version + " · " + label(r.change)) : "None"}</span>`,
      );
    }
    $("recent-highlights").innerHTML = winners.join("");
    $("rank-note").textContent =
      `Consecutive releases in ${seriesById.get(activeSeries)?.label || "the selected platform"}, within the selected version range. Metadata establishes size changes, not their cause.`;
  }
  function accounting(a, b) {
    const result = { matched: 0, added: 0, removed: 0, unresolved: 0 };
    for (const key of matchKeys) {
      const old = matchIndex.get(`${key}/${a}`) || [],
        newer = matchIndex.get(`${key}/${b}`) || [];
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
    const plotted = visibleReleases.map((r) => ({
      version: r.version,
      size: r.bytes,
      connect: true,
      description: `${r.version}: ${r.count} listed wheel files · ${r.bytes == null ? "Unknown total" : r.bytes.toLocaleString() + " bytes in total"}`,
    }));
    draw(
      "volume-chart",
      [{ rows: plotted }],
      "All listed wheels, summed release bytes",
      axisBounds(plotted.map((r) => r.size)),
    );
    $("volume-table").tBodies[0].innerHTML = [...visibleReleases]
      .reverse()
      .map((r) => {
        const i = visibleReleases.indexOf(r),
          d = i ? accounting(visibleReleases[i - 1].version, r.version) : null;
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
          `<tr><td><a href="${esc(w.url)}"><code>${esc(w.filename)}</code></a>${w.parse_error ? `<small>${esc(w.parse_error)}</small>` : ""}</td><td>${w.size == null ? "Unknown" : (w.size / 1e6).toFixed(3)}</td><td>${esc(w.uploaded ? w.uploaded.slice(0, 19).replace("T", " ") : "Unknown")}</td><td>${w.parse_error ? "Unparsed" : w.yanked ? "Yanked" + (w.yank_reason ? ": " + esc(w.yank_reason) : "") : "Listed"}</td></tr>`,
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
    for (const key of ["build", "order", "compare"])
      url.searchParams.delete(key);
    url.searchParams.set("platforms", selectedIds().join(","));
    for (const [key, value] of [
      ["series", activeSeries],
      ["release", selectedRelease],
      ["window", $("window").value],
      ["start", $("range-start").value],
      ["end", $("range-end").value],
    ]) {
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    for (const id of ["prereleases", "yanked"]) {
      if ($(id).checked) url.searchParams.set(id, "1");
      else url.searchParams.delete(id);
    }
    try {
      window.history.replaceState(null, "", url);
    } catch (_) {
      /* file:// may prohibit address updates. */
    }
  }
  function update() {
    activeReleases = releases();
    syncRange();
    const ids = selectedIds();
    if (!ids.includes(activeSeries)) activeSeries = ids[0] || null;
    const currentCount = currentCheckboxes.filter((b) => b.checked).length;
    $("all-platforms").checked =
      currentCheckboxes.length > 0 && currentCount === currentCheckboxes.length;
    $("all-platforms").indeterminate =
      currentCount > 0 && currentCount < currentCheckboxes.length;
    $("all-platforms").disabled = currentCheckboxes.length === 0;
    $("platform-count").textContent =
      `${ids.length} of ${checkboxes.length} selected`;
    familyRows = new Map(ids.map((id) => [id, rowsFor(id)]));
    history();
    volume();
    updateDetails();
  }
  function selectSeries(id, version = null) {
    if (activeSeries === id && selectedRelease === version) return;
    activeSeries = id;
    selectedRelease = version;
    updateDetails();
  }
  function variationDetails(row) {
    const panel = $("wheel-variation"),
      s = row?.spread;
    panel.hidden = !s || (!s.flagged && s.known === s.count);
    if (panel.hidden) return;
    $("variation-heading").textContent = s.flagged
      ? "Wheel sizes vary"
      : "Wheel size coverage";
    const context = `${seriesById.get(activeSeries).label.replaceAll(" · CPython", "")} · Release ${row.version}`;
    $("variation-context").textContent = context;
    $("variation-summary").textContent = spreadSummary(s);
    $("wheel-variants").querySelector("summary").textContent =
      `Compare ${s.count} wheels`;
    $("variants-table").caption.textContent = `Wheel sizes · ${context}`;
    const sorted = [...row.variants].sort(
      (a, b) =>
        (a.size == null) - (b.size == null) ||
        (a.size ?? 0) - (b.size ?? 0) ||
        a.filename.localeCompare(b.filename),
    );
    $("variants-table").tBodies[0].innerHTML = sorted
      .map((w) => {
        const representative = w.filename === row.wheel.filename;
        const python = [
          ...new Set(w.tags.map((t) => t.split("-").slice(0, 2).join("-"))),
        ]
          .sort()
          .join(", ");
        const platforms = [
          ...new Set(w.tags.map((t) => t.split("-").slice(2).join("-"))),
        ]
          .sort()
          .join(", ");
        return `<tr${representative ? ' class="representative"' : ""}><td>${mb(w.size)}${w.size == null ? "" : `<small>${w.size.toLocaleString()} bytes</small>`}</td><td>${esc(python)}</td><td><code>${esc(platforms)}</code></td><td><a href="${esc(w.url)}"><code>${esc(w.filename)}</code></a>${representative ? '<span class="badge">Representative</span>' : ""}${w.yanked ? "<small>Yanked</small>" : ""}</td></tr>`;
      })
      .join("");
  }
  function updateDetails() {
    // Update the detail panels without replacing chart points or legend buttons,
    // so keyboard focus survives choosing a different platform from the chart.
    currentRows = familyRows.get(activeSeries) || [];
    const versions = new Set(visibleReleases.map((r) => r.version));
    currentRows = currentRows
      .filter((r) => versions.has(r.version))
      .map((r) =>
        versions.has(r.previous)
          ? r
          : { ...r, previous: null, change: change(null, null) },
      );
    const latest = [...currentRows]
        .reverse()
        .find((r) => r.wheel && versions.has(r.version)),
      release = latest ? releasesByVersion.get(latest.version) : null;
    $("selected-file").textContent = latest
      ? latest.wheel.filename
      : "No representative wheel in this range";
    $("summary-cards").innerHTML =
      `<article><p>Selected wheel download</p><strong>${latest ? mb(latest.wheel.size) : "Unavailable"}</strong><small>Release ${esc(latest?.version || "unavailable")}</small>${latest ? rangeCardNote(latest.spread) : ""}</article><article><p>Change from previous comparable release</p><strong>${latest ? esc(label(latest.change)) : "Unavailable"}</strong><small>${latest?.previous ? esc(latest.previous + " → " + latest.version) : "An adjacent pair is required"}</small></article><article><p>All listed wheels in this release</p><strong>${release?.count ?? "—"} <span>files</span></strong><small>Release ${esc(latest?.version || "unavailable")}</small></article>`;
    const selectedRow = currentRows.find(
      (r) => r.version === selectedRelease && r.wheel,
    );
    if (!selectedRow) selectedRelease = null;
    variationDetails(selectedRow || latest);
    const detail = selectedRow || latest;
    $("content-link").hidden = !detail;
    $("content-link").innerHTML = detail
      ? contentAnchor(detail.previous, detail.version)
      : "";
    detailTable();
    for (const button of $("chart-legend").querySelectorAll("button"))
      button.setAttribute(
        "aria-pressed",
        button.dataset.series === activeSeries,
      );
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
    $("pair-result").innerHTML =
      `${esc(currentRows[a].version)} → ${esc(currentRows[b].version)}: ${esc(label(change(currentRows[a].wheel.size, currentRows[b].wheel.size)))}. ${b !== a + 1 ? "Warning: this comparison crosses missing or intervening releases. " : ""}${contentAnchor(currentRows[a].version, currentRows[b].version)}`;
  });
  for (const box of checkboxes) box.addEventListener("change", () => update());
  $("all-platforms").addEventListener("change", () => {
    for (const box of currentCheckboxes)
      box.checked = $("all-platforms").checked;
    update();
  });
  for (const id of ["window", "prereleases", "yanked"])
    $(id).addEventListener("change", () => update());
  for (const id of ["range-start", "range-end"])
    $(id).addEventListener("change", () => {
      $("window").value = "custom";
      if (
        releaseRank.get($("range-start").value) >
        releaseRank.get($("range-end").value)
      )
        $(id === "range-start" ? "range-end" : "range-start").value =
          $(id).value;
      update();
    });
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
  for (const el of document.querySelectorAll(".js-only")) el.hidden = false;
  update();
  fileTable();
})();
