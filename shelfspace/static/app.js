const dialog = document.querySelector("#app-dialog");
const dialogContent = document.querySelector("#dialog-content");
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

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
}

function confirmDiscard(scope) {
  return !scope.querySelector("form[data-changed]") || window.confirm("Discard unsaved changes?");
}

function enhanceNumberFields(scope) {
  for (const input of scope.querySelectorAll('label > input[type="number"]')) {
    const label = input.parentElement;
    if (label.parentElement.matches(".number-field") || input.step === "any") continue;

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

function initialize(scope) {
  enhanceNumberFields(scope);
  initializeProviderPanels(scope);
  const media = scope.querySelector("[data-media-type]");
  if (media) {
    const group = media.form.querySelector("[data-platform-group]");
    group.hidden = media.value !== "game";
    group.querySelector("select").disabled = group.hidden;
  }
  const search = scope.querySelector("[data-global-search]");
  if (search?.value) localSearch(search);
}

function visitDialog(url, trigger, form) {
  if (!form && dialog.open && !confirmDiscard(dialogContent)) return;
  if (!dialog.open) {
    dialogTrigger = trigger;
    dialogContent.replaceChildren(node("p", "notice", "Loading…"));
    dialog.showModal();
  }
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
    if (!body && response.redirected) {
      window.location.assign(response.url);
      return;
    }
    if (!main) throw new Error("Missing page content");
    if (form && response.redirected) libraryChanged = true;
    dialogContent.replaceChildren(...main.children);
    dialog.setAttribute("aria-label", body?.dataset.dialogTitle || "Shelfspace");
    dialog.scrollTop = 0;
    initialize(dialogContent);
    const focusTarget = dialogContent.querySelector("[autofocus], h1") || dialog.querySelector("[data-close]");
    if (focusTarget.tagName === "H1") focusTarget.tabIndex = -1;
    focusTarget.focus();
  }).catch(error => {
    if (error.name !== "AbortError") {
      dialogContent.prepend(node("p", "notice error", "Shelfspace could not load that view. Try again."));
    }
  });
}

dialog.addEventListener("close", () => {
  pendingPage?.abort();
  pendingSearch?.abort();
  dialogTrigger?.focus();
  dialogContent.replaceChildren();
  if (libraryChanged) {
    libraryChanged = false;
    if (window.location.pathname.startsWith("/item/")) window.location.reload();
    else refreshLibrary();
  }
});

async function refreshLibrary() {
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
providerDialog.addEventListener("close", () => {
  pendingProvider?.abort();
  providerTrigger?.focus();
});

function localSearch(input) {
  const output = input.closest(".modal-body").querySelector("[data-search-results]");
  const term = input.value.trim();
  pendingSearch?.abort();
  if (!term) {
    output.replaceChildren();
    return;
  }
  const controller = new AbortController();
  pendingSearch = controller;
  fetch("/api/search?" + new URLSearchParams({ q: term }), { signal: controller.signal })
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
          if (item.url.startsWith("/item/")) link.dataset.modal = "";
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
  providerForm.dataset.platform = providerSource?.elements.platform_id.selectedOptions[0]?.value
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
    providerSource.querySelector("[data-selected-result]").textContent =
      "Selected " + chosen.title + " from " + chosen.provider.toUpperCase() + ".";
    providerSource.querySelector("[data-add-submit]").textContent = "Save with metadata";
    providerSource.dataset.changed = "";
  } else {
    const url = new URL(providerTrigger.dataset.target, window.location.origin);
    url.searchParams.set("selection", chosen.selection);
    visitDialog(url, providerTrigger);
  }
});

document.addEventListener("click", event => {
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
  if (form) form.dataset.changed = "";
  if (input.matches("[data-global-search]")) {
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(() => localSearch(input), 220);
  }
  if (input.matches("[data-media-type]")) initialize(input.closest(".modal-body"));
  if (form?.matches("[data-add-form]") && ["title", "kind", "release_year"].includes(input.name)) {
    form.elements.selection.value = "";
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
function initializePlatforms(scope) {
  for (const section of scope.querySelectorAll("[data-platform][data-scope]")) {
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
initialize(document);
