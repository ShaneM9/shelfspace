const dialog = document.querySelector("#app-dialog");
const dialogContent = document.querySelector("#dialog-content");
const dialogSurface = dialog.querySelector(".dialog-surface");
const itemNavigation = dialog.querySelector("[data-item-neighbours]");
const providerDialog = document.querySelector("#provider-dialog");
const providerForm = document.querySelector("#provider-form");
const providerResults = document.querySelector("#provider-results");
const providerStatus = document.querySelector("#provider-status");
const providerChoose = document.querySelector("#provider-choose");
let pendingPage;
let pendingProvider;
let chosen;
let providerSource;
let providerTrigger;
let dialogTrigger;
let searchTimer;
let pendingSearch;
let libraryChanged = false;
let browseSequence;
const formBaselines = new WeakMap();

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
}

function rememberForms(scope) {
  for (const form of scope.querySelectorAll("form[data-dirty]")) {
    if (!formBaselines.has(form)) formBaselines.set(form, formValues(form));
  }
}

function formValues(form) {
  return JSON.stringify(Array.from(new FormData(form), ([name, value]) =>
    [name, value instanceof File ? (value.name ? [value.name, value.size, value.lastModified] : null) : value]));
}

function confirmDiscard(scope) {
  return !scope.querySelector("form[data-changed]") || window.confirm("Discard unsaved changes?");
}

function enhanceNumberFields(scope) {
  for (const input of scope.querySelectorAll('label > input[type="number"]')) {
    const label = input.parentElement;
    if (label.parentElement.matches(".number-field") || input.step === "any" || input.hasAttribute("data-no-stepper")) continue;

    const name = label.textContent.trim();
    const field = node("div", "number-field");
    const controls = node("div", "number-steps");
    label.before(field);
    field.append(label, controls);

    for (const [direction, action] of [["down", "Decrease"], ["up", "Increase"]]) {
      const button = node("button");
      button.type = "button";
      button.dataset.step = direction;
      button.setAttribute("aria-label", action + " " + name);
      button.disabled = input.matches(":disabled") || input.readOnly;
      button.addEventListener("click", () => {
        if (input.matches(":disabled") || input.readOnly) return;
        const previous = input.value;
        if (direction === "up") input.stepUp();
        else input.stepDown();
        if (input.value !== previous) {
          input.dispatchEvent(new Event("input", { bubbles: true }));
          input.dispatchEvent(new Event("change", { bubbles: true }));
        }
      });
      controls.append(button);
    }
  }
}

function initializeProviderPanels(scope) {
  for (const panel of scope.querySelectorAll("[data-provider-panel]")) {
    const key = "shelfspace:provider-panel:" + panel.dataset.providerPanel;
    try {
      panel.open = localStorage.getItem(key) === "open";
      panel.addEventListener("toggle", () => {
        if (panel.open) localStorage.setItem(key, "open");
        else localStorage.removeItem(key);
      });
    } catch {
      // The panels still work when browser storage is disabled.
    }
  }
}

const menu = document.querySelector(".menu-toggle");
const backTop = document.querySelector(".back-top");

function setNavigation(expanded) {
  menu.setAttribute("aria-expanded", String(expanded));
  document.body.classList.toggle("nav-expanded", expanded);
}
menu.addEventListener("click", () => setNavigation(menu.getAttribute("aria-expanded") !== "true"));
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && !document.querySelector("dialog[open]") && menu.getAttribute("aria-expanded") === "true") {
    setNavigation(false);
    menu.focus();
  }
});
document.addEventListener("click", event => {
  if (!event.target.closest("#library-nav, .menu-toggle") && matchMedia("(max-width: 900px)").matches) setNavigation(false);
  const play = event.target.closest("button[data-play]");
  if (play) {
    const { play: item, season, episode } = play.dataset;
    play.dispatchEvent(new CustomEvent("shelfspace:play", { bubbles: true, detail: { item, season, episode } }));
  }
  if (event.target.closest("[data-manage-lists]")) document.querySelector("#manage-lists").open = true;
  if (event.target.closest("[data-add-season]")) document.querySelector(".season-dialog").showModal();
  const season = event.target.closest("[data-quick-season]");
  if (season) {
    const quick = document.querySelector(".quick-season");
    const { quickSeason: number, owned, wishlist } = season.dataset;
    const removing = Boolean(owned || wishlist);
    const [add, remove] = quick.querySelectorAll("form");
    quick.querySelector("h2").textContent = (removing ? "Remove" : "Add") + " Season " + number.padStart(2, "0");
    add.hidden = removing;
    remove.hidden = !removing;
    (removing ? remove : add).elements.number.value = number;
    for (const button of remove.querySelectorAll("[name=destination]")) {
      button.hidden = !season.dataset[button.value];
      button.dataset.copyId = season.dataset[button.value] || "";
    }
    remove.querySelector("[data-remove-warning]").hidden = !owned;
    quick.showModal();
  }
});
function updateBackTop() {
  backTop.hidden = window.scrollY <= 0;
}
window.addEventListener("scroll", updateBackTop, { passive: true });
new ResizeObserver(updateBackTop).observe(document.body);
backTop.addEventListener("click", () => {
  const reduced = document.body.classList.contains("no-motion") || matchMedia("(prefers-reduced-motion: reduce)").matches;
  window.scrollTo({ top: 0, behavior: reduced ? "instant" : "smooth" });
});
document.addEventListener("change", async event => {
  const select = event.target;
  const form = select.closest("[data-status]");
  if (!form) return;
  // A quick close or next-title click must not cancel the save.
  const data = new FormData(form);
  const meter = form.querySelector("progress");
  const preview = dialog.contains(form);
  select.disabled = true;
  form.querySelector(".error")?.remove();
  try {
    const response = await fetch(form.action, {
      method: "POST", body: data, headers: { "Accept": "application/json" }
    });
    if (!response.ok) throw new Error("Save failed");
    meter.value = (await response.json()).value;
    if (preview && !form.isConnected && !dialog.open) await refreshLibrary();
    else if (preview) libraryChanged = true;
  } catch {
    select.selectedIndex = meter.value / 50;
    const scope = form.isConnected ? form : document.querySelector("#page-content");
    const warning = node("p", "notice error", "Status could not be saved. Please try again.");
    warning.setAttribute("role", "alert");
    scope.prepend(warning);
  } finally {
    select.disabled = false;
  }
});
document.addEventListener("error", event => {
  if (event.target.matches?.(".provider-still")) event.target.hidden = true;
}, true);

function initialize(scope) {
  enhanceNumberFields(scope);
  rememberForms(scope);
  initializeProviderPanels(scope);
  const media = scope.querySelector("[data-media-type]");
  if (media) {
    const group = media.form.querySelector("[data-platform-group]");
    const seasonHint = media.form.querySelector("[data-season-hint]");
    seasonHint.hidden = media.value !== "tv";
    if (media.form.elements.wish_season) media.form.elements.wish_season.disabled = seasonHint.hidden;
    group.hidden = media.value !== "game";
    group.querySelector("select").disabled = group.hidden;
    for (const panel of media.form.querySelectorAll("[data-collection-fields]")) {
      panel.hidden = panel.disabled = !panel.dataset.collectionFields.split(" ").includes(media.value);
    }
  }
  const search = scope.querySelector("[data-global-search]");
  if (search?.value) localSearch(search);
}

function itemId(url) {
  return Number(new URL(url, window.location.href).pathname.match(/^\/item\/(\d+)$/)?.[1]);
}

function captureBrowseSequence(link) {
  return link.closest("[data-shelf-stream]") || link.closest("[data-search-results], .shelf-row");
}

function browseIds(group) {
  return Array.from(group?.querySelectorAll("[data-browse-item]") || [],
    entry => Number(entry.dataset.browseItem));
}

async function updateItemNavigation(body) {
  itemNavigation.hidden = true;
  if (!body?.dataset.itemId || !browseSequence) return;
  const id = Number(body.dataset.itemId);
  let ids = browseIds(browseSequence);
  if (ids.at(-1) === id && browseSequence.dataset.more === "1") {
    await shelfStreams.get(browseSequence)?.load();
    ids = browseIds(browseSequence);
  }
  if (!body.isConnected) return;
  const position = ids.indexOf(id);
  if (position < 0) return;
  itemNavigation.hidden = ids.length < 2;
  for (const button of itemNavigation.querySelectorAll("[data-item-step]")) {
    const next = ids[position + Number(button.dataset.itemStep)];
    button.disabled = !next;
    button.onclick = next ? () => visitDialog("/item/" + next) : null;
  }
}

function visitDialog(url, trigger, form) {
  if (!form && dialog.open && !confirmDiscard(dialogContent)) return;
  if (trigger?.matches("[data-browse-item]")) browseSequence = captureBrowseSequence(trigger);
  else if (!dialog.open) browseSequence = null;
  if (!dialog.open) {
    dialogTrigger = trigger;
    dialogContent.replaceChildren(node("p", "notice", "Loading…"));
    dialog.showModal();
  }
  itemNavigation.hidden = true;
  pendingPage?.abort();
  const controller = new AbortController();
  pendingPage = controller;
  const options = { signal: controller.signal, headers: { "X-Shelfspace-Dialog": "1" } };
  if (form) {
    options.method = "POST";
    options.body = new FormData(form);
  }
  fetch(url, options).then(async response => {
    const source = new DOMParser().parseFromString(await response.text(), "text/html");
    if (controller.signal.aborted) return;
    const main = source.querySelector("#page-content");
    const body = main?.querySelector("[data-dialog-title]");
    if (response.redirected && form && itemId(response.url) && location.pathname.startsWith("/item/") &&
        !form.closest(".item-body")) {
      window.location.assign(response.url);
      return;
    }
    if (!body && response.redirected) {
      if (form && new URL(url, location.href).pathname.endsWith("/delete") &&
          document.querySelector("[data-shelf-stream]")) {
        libraryChanged = true;
        dialog.close();
        return;
      }
      window.location.assign(response.url);
      return;
    }
    if (!main) throw new Error("Missing page content");
    if (form && response.redirected) libraryChanged = true;
    dialogContent.replaceChildren(...main.children);
    dialog.setAttribute("aria-label", body?.dataset.dialogTitle || "Shelfspace");
    dialogSurface.scrollTop = 0;
    initialize(dialogContent);
    updateItemNavigation(body);
    const focusTarget = dialogContent.querySelector("[autofocus], h1") || dialog.querySelector("[data-close]");
    if (focusTarget.tagName === "H1") focusTarget.tabIndex = -1;
    focusTarget.focus({ preventScroll: true });
  }).catch(error => {
    if (error.name !== "AbortError") {
      dialogContent.prepend(node("p", "notice error", "Shelfspace could not load that view. Try again."));
    }
  });
}

dialog.addEventListener("close", () => {
  pendingPage?.abort();
  pendingSearch?.abort();
  dialogTrigger?.focus({ preventScroll: true });
  dialogContent.replaceChildren();
  browseSequence = null;
  if (libraryChanged) {
    libraryChanged = false;
    if (window.location.pathname.startsWith("/item/")) window.location.reload();
    else refreshLibrary();
  }
});

async function refreshLibrary() {
  const stream = document.querySelector("[data-shelf-stream]");
  if (stream) {
    await shelfStreams.get(stream)?.refresh();
    return;
  }
  if (document.querySelector(".analytics-page") && !location.pathname.startsWith("/analytics/health/")) {
    window.location.reload();
    return;
  }
  try {
    const response = await fetch(window.location.href);
    if (!response.ok) return;
    const source = new DOMParser().parseFromString(await response.text(), "text/html");
    const next = source.querySelector("#page-content");
    if (!next) return;
    const active = document.activeElement?.getAttribute("href");
    const page = document.querySelector("#page-content");
    page.replaceChildren(...next.children);
    initialize(page);
    initializePlatforms(page);
    if (active) {
      const matching = [...page.querySelectorAll("a")].find(link => link.getAttribute("href") === active);
      matching?.focus({ preventScroll: true });
    }
  } catch {
    // Keep the current collection visible if it could not be reloaded.
  }
}
dialog.addEventListener("cancel", event => {
  if (!confirmDiscard(dialogContent)) event.preventDefault();
});
for (const surface of [dialog, providerDialog, ...document.querySelectorAll(".quick-season, .season-dialog")]) {
  let startedOutside = false;
  function outside(event) {
    if (surface === dialog) return event.target === dialog;
    const bounds = surface.getBoundingClientRect();
    return event.target === surface && (event.clientX < bounds.left || event.clientX > bounds.right ||
      event.clientY < bounds.top || event.clientY > bounds.bottom);
  }
  surface.addEventListener("pointerdown", event => { startedOutside = outside(event); });
  surface.addEventListener("click", event => {
    if (startedOutside && outside(event) && (surface !== dialog || confirmDiscard(dialogContent))) surface.close();
    startedOutside = false;
  });
}

providerDialog.addEventListener("close", () => {
  pendingProvider?.abort();
  providerTrigger?.focus();
});

function localSearch(input) {
  const output = input.closest(".modal-body").querySelector("[data-search-results]");
  const term = input.value.trim();
  const letter = input.closest(".modal-body").querySelector("[data-search-letter][aria-pressed=true]")?.dataset.searchLetter || "";
  pendingSearch?.abort();
  if (!term && !letter) {
    output.replaceChildren();
    return;
  }
  const controller = new AbortController();
  pendingSearch = controller;
  fetch("/api/search?" + new URLSearchParams({ q: term, letter }), { signal: controller.signal })
    .then(response => {
      if (!response.ok) throw new Error("Search failed");
      return response.json();
    }).then(groups => {
      output.replaceChildren();
      for (const [label, items] of Object.entries(groups)) {
        output.append(node("h2", "", label));
        for (const item of items) {
          const link = node("a", "local-result");
          link.href = item.url;
          if (itemId(item.url)) {
            link.dataset.modal = "";
            link.dataset.browseItem = itemId(item.url);
          }
          if (item.image) {
            const image = node("img");
            image.src = item.image;
            image.alt = "";
            link.append(image);
          }
          const description = node("span");
          description.append(node("strong", "", item.title));
          if (item.meta) description.append(node("small", "", item.meta));
          link.append(description);
          output.append(link);
        }
      }
      if (!Object.keys(groups).length) output.append(node("p", "muted", "No matching titles or lists."));
    }).catch(error => {
      if (error.name !== "AbortError") output.replaceChildren(node("p", "notice error", "Search is unavailable."));
    });
}

async function openProvider(trigger) {
  providerTrigger = trigger;
  providerSource = trigger.closest("[data-add-form]");
  providerForm.dataset.kind = providerSource?.elements.kind.value || trigger.dataset.kind;
  providerForm.dataset.platform = providerForm.dataset.kind === "game" && providerSource?.elements.platform_id.selectedOptions[0]?.value
    ? providerSource.elements.platform_id.selectedOptions[0].textContent : trigger.dataset.platform || "";
  providerForm.elements.strict_platform.checked = false;
  document.querySelector("#provider-platform-filter").hidden = !providerForm.dataset.platform;
  providerForm.elements.q.value = providerSource?.elements.title.value || trigger.dataset.query || "";
  providerForm.elements.year.value = providerSource?.elements.release_year.value || trigger.dataset.year || "";
  providerResults.replaceChildren();
  providerStatus.textContent = "";
  providerChoose.disabled = true;
  chosen = null;
  providerDialog.showModal();
  const picker = providerForm.elements.provider;
  while (picker.options.length > 2) picker.remove(2);
  picker.value = "preferred";
  try {
    const response = await fetch("/api/metadata/providers/" + encodeURIComponent(providerForm.dataset.kind));
    const data = await response.json();
    if (!providerDialog.open || providerTrigger !== trigger) return;
    if (data.providers?.length === 0) {
      providerStatus.textContent = "No providers enabled. Enable one in Settings or close this window to enter details manually.";
      return;
    }
    for (const entry of data.providers || []) picker.add(new Option(entry.name, entry.id));
  } catch {
    // Preferred and all-provider searches are still available.
  }
  if (providerDialog.open && providerTrigger === trigger && providerForm.elements.q.value.trim()) {
    providerForm.requestSubmit();
  }
}

providerForm.addEventListener("submit", async event => {
  event.preventDefault();
  pendingProvider?.abort();
  const controller = new AbortController();
  pendingProvider = controller;
  const query = new URLSearchParams(new FormData(providerForm));
  query.set("kind", providerForm.dataset.kind);
  query.set("platform", providerForm.dataset.platform);
  providerStatus.textContent = "Searching the metadata provider…";
  providerResults.replaceChildren();
  providerChoose.disabled = true;
  chosen = null;
  try {
    const response = await fetch("/api/metadata/search?" + query, { signal: controller.signal });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Metadata search failed.");
    if (controller.signal.aborted) return;
    const status = data.results.length ? "Select a result to continue." : "No matching provider titles.";
    providerStatus.textContent = [status, ...(data.warnings || [])].join(" ");
    for (const result of data.results) {
      const option = node("label", "provider-result");
      const radio = node("input");
      radio.type = "radio";
      radio.name = "provider-result";
      radio.addEventListener("change", () => {
        chosen = result;
        providerChoose.disabled = false;
      });
      const thumbnail = result.thumbnail ? node("img") : null;
      if (thumbnail) {
        thumbnail.src = result.thumbnail;
        thumbnail.alt = "";
        thumbnail.loading = "lazy";
        thumbnail.addEventListener("error", () => thumbnail.remove());
      }
      const description = node("span");
      description.append(node("strong", "", result.title));
      const labels = [result.release_year, result.type === "tv" ? "TV" : result.type, result.platforms,
        result.region, result.edition, result.provider.toUpperCase()].filter(Boolean);
      description.append(node("small", "", labels.join(" · ")));
      if (result.original && result.original !== result.title) description.append(node("small", "", result.original));
      if (result.desc) description.append(node("small", "", result.desc));
      option.append(radio);
      if (thumbnail) option.append(thumbnail);
      option.append(description);
      providerResults.append(option);
    }
  } catch (error) {
    if (error.name !== "AbortError") providerStatus.textContent = error.message;
  }
});

providerChoose.addEventListener("click", () => {
  if (!chosen) return;
  providerDialog.close();
  if (providerSource) {
    if (!providerSource.elements.selection.value) {
      providerSource.elements.local_title.value = providerSource.elements.title.value || providerForm.elements.q.value;
    }
    providerSource.elements.selection.value = chosen.selection;
    providerSource.elements.title.value = chosen.title;
    if (chosen.release_year) providerSource.elements.release_year.value = chosen.release_year;
    if (chosen.region && !providerSource.elements.region.value) providerSource.elements.region.value = chosen.region;
    providerSource.querySelector("[data-artwork-toggle]").hidden = false;
    providerSource.querySelector("[data-clear-selection]").hidden = false;
    const manual = providerSource.querySelector("[data-manual-details]");
    if (manual) manual.disabled = manual.hidden = true;
    const classification = ["sports", "music"].includes(providerForm.dataset.kind)
      ? (chosen.type === "tv" ? " (TV)" : " (movie)") : "";
    providerSource.querySelector("[data-selected-result]").textContent =
      "Selected " + chosen.title + " from " + chosen.provider.toUpperCase() + classification + ".";
    providerSource.querySelector("[data-add-submit]").textContent = "Save with metadata";
    providerSource.dataset.changed = "";
  } else {
    const url = new URL(providerTrigger.dataset.target, window.location.origin);
    url.searchParams.set("selection", chosen.selection);
    visitDialog(url, providerTrigger);
  }
});

document.addEventListener("click", event => {
  const manual = event.target.closest("[data-clear-selection]");
  if (manual) {
    const title = manual.form.elements.title;
    title.dispatchEvent(new Event("input", { bubbles: true }));
    title.focus();
    return;
  }
  const shelfLetter = event.target.closest("[data-shelf-letter]");
  if (shelfLetter && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
    event.preventDefault();
    const form = shelfLetter.closest("form");
    form.elements.letter.value = shelfLetter.dataset.shelfLetter;
    form.requestSubmit();
    return;
  }
  const searchLetter = event.target.closest("[data-search-letter]");
  if (searchLetter) {
    for (const button of searchLetter.parentElement.querySelectorAll("[data-search-letter]")) {
      button.setAttribute("aria-pressed", button === searchLetter ? "true" : "false");
    }
    localSearch(searchLetter.closest(".modal-body").querySelector("[data-global-search]"));
    return;
  }
  const dismiss = event.target.closest("[data-dismiss-settings-notice]");
  if (dismiss) {
    const notices = dismiss.closest(".settings-notices");
    dismiss.closest(".notice").remove();
    const next = notices.querySelector("button");
    if (next) next.focus();
    else {
      notices.remove();
      document.querySelector(".settings-heading a")?.focus({ preventScroll: true });
    }
    return;
  }
  const close = event.target.closest("[data-close]");
  if (close) {
    const surface = close.closest("dialog");
    if (surface !== dialog || confirmDiscard(dialogContent)) surface.close();
  }
  const provider = event.target.closest("[data-provider]");
  if (provider) openProvider(provider);
  const link = event.target.closest("a[data-modal]");
  if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
  event.preventDefault();
  visitDialog(link.href, link);
});

document.addEventListener("submit", event => {
  const form = event.target;
  if (event.defaultPrevented || form === providerForm) return;
  if (form.matches(".quick-season form")) {
    if (form.elements.copy_id) form.elements.copy_id.value = event.submitter.dataset.copyId;
    if (form.getAttribute("aria-busy") === "true") return event.preventDefault();
    form.setAttribute("aria-busy", "true");
    event.submitter.textContent = "Saving…";
  }
  if (form.matches("[data-season-lookup]")) {
    const button = form.querySelector("button");
    button.textContent = form.action.endsWith("/refresh") ? "Refreshing season…" : "Adding season…";
    button.disabled = true;
  }
  if (form.matches("[data-catalogue-refresh]")) form.querySelector("output").textContent = "Downloading or checking the platform index…";
  if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) {
    event.preventDefault();
    return;
  }
  if (!dialogContent.contains(form) || form.method.toLowerCase() !== "post") return;
  event.preventDefault();
  delete form.dataset.changed;
  visitDialog(form.action, null, form);

});

document.addEventListener("input", event => {
  const input = event.target;
  const form = input.closest("form[data-dirty]");
  if (form) form.toggleAttribute("data-changed", formValues(form) !== formBaselines.get(form));
  if (input.matches("[data-global-search]")) {
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(() => localSearch(input), 220);
  }
  if (input.matches("[data-media-type]")) initialize(input.closest(".modal-body"));
  if (form?.matches("[data-add-form]") && ["title", "kind", "release_year"].includes(input.name)) {
    form.elements.selection.value = "";
    form.elements.local_title.value = "";
    form.querySelector("[data-clear-selection]").hidden = true;
    const manual = form.querySelector("[data-manual-details]");
    if (manual) manual.disabled = manual.hidden = false;
    form.querySelector("[data-artwork-toggle]").hidden = true;
    form.querySelector("[data-selected-result]").textContent = "";
    form.querySelector("[data-add-submit]").textContent = "Save manually";
  }
});

window.addEventListener("beforeunload", event => {
  if (!document.querySelector("form[data-changed]")) return;
  event.preventDefault();
  event.returnValue = "";
});
document.addEventListener("submit", event => {
  if (!event.defaultPrevented) delete event.target.dataset.changed;
});
document.addEventListener("keydown", event => {
  if (event.key !== "/" || event.ctrlKey || event.metaKey || dialog.open ||
      ["INPUT", "TEXTAREA", "SELECT"].includes(event.target.tagName)) return;
  const search = document.querySelector(".topbar a[data-modal]");
  if (search) {
    event.preventDefault();
    visitDialog(search.href, search);
  }
});
const shelfStreams = new WeakMap();

function initializeShelf(scope) {
  const shelf = scope.querySelector("[data-shelf-stream]");
  if (!shelf || shelfStreams.has(shelf)) return;
  const state = scope.querySelector("[data-shelf-state]");
  const status = state.querySelector("[data-shelf-status]");
  let control = state.querySelector("[data-load-shelf]");
  let pending, retry = false;
  const observer = new IntersectionObserver(entries => {
    if (entries.some(entry => entry.isIntersecting) && !retry) load();
  }, { rootMargin: "360px" });
  const ids = new Set(browseIds(shelf));

  function message(text) { status.textContent = text; }
  function updateState(batch) {
    Object.assign(shelf.dataset, { next: batch.dataset.next, total: batch.dataset.total, more: batch.dataset.more });
    if (shelf.dataset.more === "1") {
      if (!control) {
        control = node("a", "button secondary", "Load more");
        control.dataset.loadShelf = "";
        state.append(control);
      }
      const next = new URL(shelf.dataset.batchUrl, location.href);
      next.searchParams.delete("fragment");
      next.searchParams.set("offset", shelf.dataset.next);
      control.href = next;
      control.textContent = "Load more";
      observer.observe(control);
    } else if (control) {
      observer.unobserve(control);
      control.remove();
      control = null;
    }
    const count = shelf.dataset.total;
    message(count + (count === "1" ? " matching item" : " matching items") +
      (shelf.dataset.more === "0" && count !== "0" ? " / End of collection" : ""));
  }

  async function requestBatch(offset, limit, signal) {
    const url = new URL(shelf.dataset.batchUrl, location.href);
    url.searchParams.set("offset", offset);
    if (limit) url.searchParams.set("limit", limit);
    const response = await fetch(url, { signal });
    if (!response.ok) throw new Error("Collection unavailable");
    const source = new DOMParser().parseFromString(await response.text(), "text/html");
    const batch = source.querySelector("[data-shelf-stream]");
    if (!batch) throw new Error("Collection batch missing");
    return batch;
  }

  function appendBatch(batch) {
    const groups = new Map(Array.from(shelf.children, group => [group.dataset.shelfGroup, group]));
    for (const group of batch.children) {
      for (const card of group.querySelectorAll("[data-browse-item]")) {
        const id = Number(card.dataset.browseItem);
        if (ids.has(id)) card.remove();
        else ids.add(id);
      }
      const existing = groups.get(group.dataset.shelfGroup);
      if (existing) {
        const row = group.matches(".shelf-row") ? group : group.querySelector(".shelf-row");
        if (row?.children.length) {
          const target = existing.matches(".shelf-row") ? existing : existing.querySelector(".shelf-row");
          if (target) target.append(...row.children);
          else {
            existing.querySelector(".platform-empty")?.remove();
            existing.append(row);
          }
        }
      } else if (group.querySelector("[data-browse-item]")) {
        const following = Array.from(shelf.children).find(candidate => candidate.dataset.groupName &&
          (!group.dataset.groupName || Number(candidate.dataset.groupOrder) > Number(group.dataset.groupOrder) ||
           (candidate.dataset.groupOrder === group.dataset.groupOrder &&
            candidate.dataset.groupName.localeCompare(group.dataset.groupName) > 0)));
        shelf.insertBefore(group, group.dataset.groupName ? following || null : null);
      }
    }
    initializePlatforms(shelf);
    updateState(batch);
  }

  function load() {
    if (pending) return pending.task;
    if (shelf.dataset.more !== "1") return Promise.resolve();
    retry = false;
    if (control) observer.unobserve(control);
    message("Loading more titles...");
    const controller = new AbortController();
    const task = requestBatch(shelf.dataset.next, null, controller.signal).then(appendBatch).catch(error => {
      if (error.name === "AbortError") return;
      retry = true;
      control.textContent = "Retry";
      message("Could not load more titles.");
    }).finally(() => {
      if (pending?.controller !== controller) return;
      pending = null;
      if (control && !retry) observer.observe(control);
    });
    pending = { controller, task };
    return task;
  }

  function anchor() {
    const cards = [...shelf.querySelectorAll("[data-browse-item]")].filter(card => card.getClientRects().length);
    const card = cards.find(item => item.getBoundingClientRect().bottom > 100);
    return { id: card?.dataset.browseItem, top: card?.getBoundingClientRect().top,
             index: card ? [...shelf.querySelectorAll("[data-browse-item]")].indexOf(card) : 0, y: window.scrollY };
  }

  function restore(position, skipped = 0) {
    const cards = [...shelf.querySelectorAll("[data-browse-item]")];
    const target = cards.find(card => card.dataset.browseItem === position.id) ||
      cards[Math.max(0, Math.min(cards.length - 1, position.index - skipped))];
    if (target?.getClientRects().length && position.top !== undefined) {
      window.scrollBy(0, target.getBoundingClientRect().top - position.top);
      return target;
    }
    window.scrollTo(0, position.y || 0);
    return target;
  }

  async function refresh(position = anchor(), requested = Number(shelf.dataset.next)) {
    const active = document.activeElement?.dataset.browseItem;
    pending?.controller.abort();
    pending = null;
    if (control) observer.unobserve(control);
    const base = Number(shelf.dataset.offset);
    const offset = requested - base > 480 ? Math.max(base, position.index + base - 48) : base;
    const controller = new AbortController();
    const task = requestBatch(offset, Math.max(48, requested - offset), controller.signal).then(async batch => {
      if (offset && !batch.querySelector("[data-browse-item]")) {
        batch = await requestBatch(Math.max(0, Number(batch.dataset.total) - 48), 48, controller.signal);
      }
      if (controller.signal.aborted) return;
      shelf.replaceChildren(...batch.children);
      shelf.dataset.offset = batch.dataset.offset;
      ids.clear();
      browseIds(shelf).forEach(id => ids.add(id));
      initializePlatforms(shelf);
      updateState(batch);
      const nearest = restore(position, Number(batch.dataset.offset) - base);
      if (active) (shelf.querySelector('[data-browse-item="' + active + '"]') || nearest)?.focus({ preventScroll: true });
    }).catch(error => {
      if (error.name !== "AbortError") message("Could not refresh the collection.");
    }).finally(() => {
      if (pending?.controller !== controller) return;
      pending = null;
      if (control && !retry) observer.observe(control);
    });
    pending = { controller, task };
    await task;
  }

  state.addEventListener("click", event => {
    if (!event.target.closest("[data-load-shelf]")) return;
    event.preventDefault();
    load();
  });
  window.addEventListener("pagehide", () => {
    pending?.controller.abort();
    history.replaceState({ ...history.state, shelf: { position: anchor(), next: Number(shelf.dataset.next) } }, "");
  });
  const restored = performance.getEntriesByType("navigation")[0]?.type === "back_forward" && history.state?.shelf;
  shelfStreams.set(shelf, { load, refresh });
  if (restored) refresh(restored.position, restored.next);
  else if (control) observer.observe(control);
}

function initializePlatforms(scope) {
  for (const section of scope.querySelectorAll("[data-platform][data-scope]")) {
    if (section.dataset.platformReady) continue;
    section.dataset.platformReady = "true";
    const key = "shelfspace:" + section.dataset.scope + ":" + section.dataset.platform;
    try {
      section.open = localStorage.getItem(key) !== "closed";
      section.addEventListener("toggle", () => localStorage.setItem(key, section.open ? "open" : "closed"));
    } catch {
      // Platform sections still work when browser storage is disabled.
    }
  }
}
initializePlatforms(document);
initializeShelf(document);
initialize(document);


document.addEventListener("submit", event => {
  const form = event.target;
  if (!form.matches("form[data-transfer-status]") || event.defaultPrevented) return;
  form.querySelector("output").textContent = form.dataset.transferStatus;
  form.closest("section").querySelectorAll('button[type="submit"]').forEach(button => { button.disabled = true; });
});
window.addEventListener("pageshow", () => {
  for (const form of document.querySelectorAll("form[data-transfer-status]")) {
    form.querySelector("output").textContent = "";
    form.querySelector('button[type="submit"]').disabled = false;
  }
});

const updatePanel = document.querySelector("[data-update-status-url]");
if (updatePanel?.dataset.updatePoll === "yes") {
  const notice = updatePanel.querySelector("[data-update-live]");
  const deadline = Date.now() + 25 * 60 * 1000;
  let waitingForHost = updatePanel.dataset.updateHost === "yes";
  async function pollUpdate() {
    try {
      const response = await fetch(updatePanel.dataset.updateStatusUrl, {
        cache: "no-store", signal: AbortSignal.timeout(5000)
      });
      if (response.status === 401) {
        notice.textContent = "Sign in again to view the update result.";
        return;
      }
      if (!response.ok) throw new Error("Waiting for Shelfspace");
      const status = await response.json();
      waitingForHost ||= status.updater.busy === true;
      if (waitingForHost && !status.updater.connected) throw new Error("Waiting for the host updater");
      if (!status.checking && !status.updater.busy) {
        window.location.reload();
        return;
      }
      notice.textContent = status.updater.message || "Checking for updates…";
    } catch {
      notice.textContent = "Shelfspace is restarting. Waiting to reconnect…";
    }
    if (Date.now() < deadline) window.setTimeout(pollUpdate, 2500);
    else notice.textContent = "Automatic reconnection ended. Reopen Software Updates to see the result.";
  }
  window.setTimeout(pollUpdate, 2500);
}

const offlineArt = document.querySelector("[data-offline-art]");
offlineArt?.addEventListener("submit", async event => {
  event.preventDefault();
  const start = offlineArt.querySelector("[type=submit]");
  const stop = offlineArt.querySelector("[type=button]");
  const progress = offlineArt.querySelector("progress");
  const status = offlineArt.querySelector("output");
  if (start.disabled) return;
  let stopping = false;
  let saved = 0;
  let missing = 0;
  start.disabled = true;
  stop.hidden = false;
  stop.onclick = () => {
    stopping = true;
    stop.disabled = true;
    status.textContent = "Stopping after this season…";
  };
  async function post(action, job) {
    const data = new FormData(offlineArt);
    data.set("action", action);
    if (job) {
      data.set("item", job.item);
      data.set("number", job.number);
    }
    const response = await fetch(offlineArt.action, {method: "POST", body: data});
    if (!response.ok) throw new Error("Download interrupted");
    return response.json();
  }
  try {
    status.textContent = "Checking local artwork…";
    const plan = await post("plan");
    const {jobs, disabled} = plan;
    const coverage = document.querySelector("[data-art-coverage]");
    coverage.textContent = plan.saved + " of " + plan.total;
    const total = jobs.reduce((sum, job) => sum + job.count, 0);
    progress.max = total || 1;
    progress.value = 0;
    progress.hidden = !total;
    for (const job of jobs) {
      if (stopping) break;
      status.textContent = "Checked " + progress.value + " of " + total + " images. Keep this page open.";
      const result = await post("save", job);
      saved += result.saved;
      coverage.textContent = (plan.saved + saved) + " of " + plan.total;
      missing += result.missing;
      progress.value += job.count;
      if (result.stopped) {
        stopping = true;
        break;
      }
    }
    status.textContent = (stopping ? "Stopped. " : "") +
      (total ? saved + " images saved. " : "No missing images from enabled providers. ") +
      (disabled ? disabled + " images need a disabled provider. " : "") +
      (missing || stopping ? "Run again later to retry missing images." : "");
  } catch {
    status.textContent = "Download interrupted. Completed seasons are saved. Run again to resume.";
  } finally {
    start.disabled = false;
    stop.disabled = false;
    stop.hidden = true;
    stop.onclick = null;
  }
});
