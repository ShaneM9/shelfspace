(() => {
  const prefersReducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches ||
    document.body.classList.contains("no-motion");
  const style = getComputedStyle(document.documentElement);

  function formatBytes(value) {
    if (!value) return "0 B";
    const units = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"];
    const index = Math.min(units.length - 1, Math.floor(Math.log(value) / Math.log(1024)));
    return (value / 1024 ** index).toFixed(index ? 1 : 0) + " " + units[index];
  }

  function renderChart(surface) {
    if (!window.Chart) return;
    const data = JSON.parse(surface.dataset.chart);
    const donut = data.kind === "doughnut";
    const scatter = data.kind === "scatter";
    const horizontal = data.kind === "horizontal";
    if (horizontal) surface.style.setProperty("--chart-height", Math.max(185, data.labels.length * 26 + 34) + "px");
    Chart.defaults.color = style.getPropertyValue("--muted").trim();
    Chart.defaults.font.family = style.fontFamily;
    const datasets = data.series.map(series => ({
      label: series.label, data: series.data, backgroundColor: series.colour,
      borderColor: series.colour,
      borderWidth: data.kind === "line" ? 2 : 0,
      pointRadius: scatter ? context => Math.min(10, 2 + Math.sqrt(context.raw?.count || 1)) :
        data.labels.length < 48 ? 2 : 0,
      borderRadius: donut ? 7 : 3, spacing: donut ? 4 : 0,
      tension: 0.23, spanGaps: false,
    }));
    if (scatter) datasets.unshift({
      type: "line", label: "Agreement", data: [{x: 0, y: 0}, {x: 10, y: 10}],
      borderColor: "#a5a9cf", borderWidth: 1, borderDash: [5, 5], pointRadius: 0,
      order: 1,
    });
    new Chart(surface.querySelector("canvas"), {
      type: horizontal ? "bar" : data.kind,
      data: { labels: scatter ? undefined : data.labels, datasets },
      plugins: donut ? [{
        id: "shelfspaceDonutCenter",
        afterLayout(chart) {
          const area = chart.chartArea;
          surface.style.setProperty("--donut-center", (area.top + area.bottom) / 2 + "px");
        },
      }] : [],
      options: {
        animation: prefersReducedMotion ? false : { duration: 300 },
        responsive: true, maintainAspectRatio: false, indexAxis: horizontal ? "y" : "x",
        cutout: "68%",
        interaction: { intersect: false, mode: donut || scatter ? "nearest" : "index" },
        plugins: {
          legend: { display: donut || scatter || data.series.length > 1, position: "bottom",
                    labels: { boxWidth: 10, usePointStyle: true } },
          tooltip: { callbacks: { label(context) {
            if (donut) {
              const total = context.dataset.data.reduce((sum, value) => sum + value, 0);
              const percentage = total ? (100 * context.raw / total).toFixed(1) : "0";
              return context.label + ": " + context.raw + " (" + percentage + "%)";
            }
            if (data.units === "bytes") return context.dataset.label + ": " + formatBytes(context.raw);
            if (scatter && context.raw.count) return context.raw.count + " titles";
            return context.dataset.label + ": " + context.formattedValue;
          } } },
        },
        scales: donut ? {} : scatter ? {
          x: { type: "linear", min: 0, max: 10, title: { display: true, text: "Community / 10" } },
          y: { type: "linear", min: 0, max: 10, title: { display: true, text: "Personal / 10" } },
        } : {
          x: { stacked: data.stacked || false, grid: { color: "#ffffff0d" },
               ticks: { maxRotation: 0, maxTicksLimit: horizontal ? 6 : 12, precision: 0,
                 ...(data.units === "bytes" && { callback: formatBytes }) } },
          y: { stacked: data.stacked || false, grid: { color: "#ffffff0d" },
               beginAtZero: !horizontal, ticks: { precision: 0 } },
        },
      },
    });
  }

  const surfaces = document.querySelectorAll("[data-chart]");
  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        observer.unobserve(entry.target);
        renderChart(entry.target);
      }
    }, { rootMargin: "180px" });
    surfaces.forEach(surface => observer.observe(surface));
  } else surfaces.forEach(renderChart);

  function element(tag, content) {
    const node = document.createElement(tag);
    if (content) node.textContent = content;
    return node;
  }

  const storage = document.querySelector("[data-storage-url]");
  async function refreshStorage() {
    const status = storage.querySelector("[data-storage-status]");
    try {
      const response = await fetch(storage.dataset.storageUrl);
      if (!response.ok) throw new Error("Storage request failed");
      const { result, pending } = await response.json();
      if (result) {
        const breakdown = element("div");
        breakdown.className = "storage-segments";
        breakdown.setAttribute("aria-hidden", "true");
        const totals = new Map();
        result.rows.forEach(row => totals.set(row.group, (totals.get(row.group) || 0) + row.bytes));
        for (const [group, bytes] of totals) {
          if (!bytes) continue;
          const segment = element("span");
          segment.style.flexGrow = bytes / result.total;
          segment.title = group;
          breakdown.append(segment);
        }
        const total = element("strong", result.total_display);
        total.className = "storage-total";
        const table = element("table");
        const head = table.createTHead().insertRow();
        ["Location", "Category", "Measured size"].forEach(label => {
          const cell = element("th", label);
          cell.scope = "col";
          head.append(cell);
        });
        const body = table.createTBody();
        for (const row of result.rows) {
          const tr = body.insertRow();
          const label = element("th", row.label);
          label.scope = "row";
          tr.append(label, element("td", row.group), element("td", row.display));
        }
        storage.querySelector("[data-storage-result]").replaceChildren(total, breakdown, table);
        const stamp = new Date(result.measured_at).toLocaleString();
        status.textContent = `${result.total_display} measured · ${stamp}` +
          (result.skipped ? ` · ${result.skipped} inaccessible or linked locations skipped` : "") +
          (pending ? " · Refreshing…" : "");
      } else if (!pending) status.textContent = "Storage measurement is unavailable.";
      if (pending) window.setTimeout(refreshStorage, 500);
    } catch {
      status.textContent = "Storage measurement is unavailable.";
    }
  }
  if (storage) refreshStorage();

  const quality = document.querySelector("[data-quality-profile]");
  quality?.addEventListener("change", () => {
    document.querySelector("[data-custom-bitrate]").hidden = quality.value !== "custom";
  });
  const picker = document.querySelector("[data-picker-url]");
  let activePicker;
  let pickMedia;
  const recentPicks = [];
  const tryAgain = picker?.querySelector("[data-pick-again]");
  picker?.addEventListener("click", async event => {
    const button = event.target.closest("[data-pick], [data-pick-again]");
    if (!button) return;
    activePicker?.abort();
    const controller = new AbortController();
    activePicker = controller;
    const result = picker.querySelector("[data-picker-result]");
    const url = new URL(picker.dataset.pickerUrl, window.location.origin);
    pickMedia = button.dataset.pick || pickMedia || "all";
    url.searchParams.set("media", pickMedia);
    recentPicks.forEach(id => url.searchParams.append("exclude", id));
    if (picker.querySelector("[data-picker-pending]").checked) url.searchParams.set("pending", "yes");
    result.replaceChildren(element("p", "Picking from your collection…"));
    try {
      const response = await fetch(url, { signal: controller.signal });
      if (!response.ok) throw new Error("Picker unavailable");
      const { item } = await response.json();
      if (!item) {
        result.replaceChildren(element("p", "No owned titles match this pick. Try another category or clear the progress filter."));
        return;
      }
      if (!recentPicks.includes(item.id)) recentPicks.unshift(item.id);
      recentPicks.length = Math.min(recentPicks.length, 8);
      tryAgain.hidden = false;
      const link = element("a", item.title);
      link.href = item.url;
      link.className = "picker-title";
      link.dataset.modal = "";
      const copy = element("div");
      const progress = [item.progress, item.progress_percent === null ? null : item.progress_percent + "% manual progress"]
        .filter(Boolean).join(" / ");
      const meta = [item.media, item.year, item.platform, progress,
        item.runtime ? item.runtime + " min" : null].filter(Boolean);
      copy.append(link, element("p", meta.join(" / ")));
      if (item.genres.length) copy.append(element("p", item.genres.join(", ")));
      if (item.description) copy.append(element("p", item.description));
      const ratings = [];
      if (item.personal !== null) ratings.push("Personal " + item.personal.toFixed(1) + " / 10");
      if (item.community !== null) ratings.push("Community " + item.community.toFixed(1) + " / 10");
      if (ratings.length) copy.append(element("small", ratings.join(" / ")));
      result.replaceChildren(copy);
      if (item.cover) {
        const image = element("img");
        image.src = item.cover;
        image.alt = "";
        image.className = "picker-cover";
        result.prepend(image);
      }
      if (item.backdrop) {
        const image = element("img");
        image.className = "analytics-backdrop";
        image.src = item.backdrop;
        image.alt = "";
        result.prepend(image);
      }
      if (!prefersReducedMotion) result.animate([{ opacity: .35, transform: "translateY(4px)" }, { opacity: 1, transform: "none" }],
                                                { duration: 240 });
    } catch (error) {
      if (error.name !== "AbortError") result.replaceChildren(element("p", "The picker is unavailable."));
    }
  });
  const yearBrowser = document.querySelector("[data-year-url]");
  if (yearBrowser) {
    const yearButtons = [...yearBrowser.querySelectorAll("[data-year]")];
    const mediaButtons = [...yearBrowser.querySelectorAll("[data-year-media]")];
    const status = yearBrowser.querySelector("[data-year-status]");
    const result = yearBrowser.querySelector("[data-year-result]");
    let year = yearButtons[0].dataset.year;
    let media = "all";
    let activeYear;
    async function loadYear() {
      activeYear?.abort();
      const controller = new AbortController();
      activeYear = controller;
      const url = new URL(yearBrowser.dataset.yearUrl, location.origin);
      url.searchParams.set("year", year);
      url.searchParams.set("media", media);
      status.textContent = "Loading titles...";
      result.setAttribute("aria-busy", "true");
      try {
        const response = await fetch(url, { signal: controller.signal });
        if (!response.ok) throw new Error("Year unavailable");
        const data = await response.json();
        if (data.backdrop) yearBrowser.style.setProperty("--year-art", "url(" + JSON.stringify(data.backdrop) + ")");
        else yearBrowser.style.removeProperty("--year-art");
        result.replaceChildren(...data.items.map(item => {
          const link = element("a");
          link.className = "year-title";
          link.href = item.url;
          link.dataset.modal = "";
          if (item.cover) {
            const image = element("img");
            image.src = item.cover;
            image.alt = "";
            image.loading = "lazy";
            link.append(image);
          }
          link.append(element("strong", item.title), element("small", item.media));
          return link;
        }));
        status.textContent = data.items.length
          ? data.items.length + (data.items.length === 1 ? " title from " : " titles from ") + year
          : "No titles match this year and media type.";
      } catch (error) {
        if (error.name !== "AbortError") status.textContent = "Unable to load titles.";
      } finally {
        if (activeYear === controller) result.removeAttribute("aria-busy");
      }
    }
    function bindOptions(buttons, update) {
      buttons.forEach(button => button.addEventListener("click", () => {
        buttons.forEach(option => option.setAttribute("aria-pressed", String(option === button)));
        update(button);
        loadYear();
      }));
    }
    bindOptions(yearButtons, button => { year = button.dataset.year; });
    bindOptions(mediaButtons, button => { media = button.dataset.yearMedia; });
    loadYear();
  }

  const gallery = document.querySelector("[data-community-gallery]");
  gallery?.addEventListener("click", event => {
    const selected = event.target.closest("[data-gallery-button]");
    if (!selected) return;
    gallery.querySelectorAll("[data-gallery-button]").forEach(button =>
      button.setAttribute("aria-pressed", String(button === selected)));
    gallery.querySelectorAll("[data-gallery-panel]").forEach(panel => {
      panel.hidden = panel.dataset.galleryPanel !== selected.dataset.galleryButton;
    });
  });

  const wrap = document.querySelector("[data-wrap]");
  const wrapTrigger = document.querySelector("[data-open-wrap]");
  if (wrap && wrapTrigger) {
    const slides = [...wrap.querySelectorAll("[data-wrap-slide]")];
    const previous = wrap.querySelector("[data-wrap-prev]");
    const next = wrap.querySelector("[data-wrap-next]");
    let position = 0;
    function showSlide(index) {
      position = Math.max(0, Math.min(slides.length - 1, index));
      slides.forEach((slide, index) => { slide.hidden = index !== position; });
      previous.disabled = position === 0;
      next.disabled = position === slides.length - 1;
      if (!prefersReducedMotion && wrap.open) slides[position].animate(
        [{ opacity: .35, transform: "translateY(6px)" }, { opacity: 1, transform: "none" }], { duration: 220 });
      wrap.querySelector("[data-wrap-counter]").textContent = (position + 1) + " / " + slides.length;
    }
    wrapTrigger.addEventListener("click", () => {
      showSlide(0);
      wrap.showModal();
    });
    wrap.querySelector("[data-wrap-close]").addEventListener("click", () => wrap.close());
    wrap.addEventListener("close", () => wrapTrigger.focus({ preventScroll: true }));
    previous.addEventListener("click", () => showSlide(position - 1));
    next.addEventListener("click", () => showSlide(position + 1));
    wrap.addEventListener("keydown", event => {
      if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault();
        showSlide(position + (event.key === "ArrowRight" ? 1 : -1));
      }
    });
  }
})();