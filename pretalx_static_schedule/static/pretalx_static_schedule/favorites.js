(() => {
  const status = document.querySelector("[data-favorites-status]");
  const empty = document.querySelector("[data-favorites-empty]");
  function showStatus(message) {
    if (!status) return;
    status.textContent = message;
    status.hidden = message === "";
  }

  if (location.protocol === "file:") {
    if (empty) showStatus("Open the schedule through a local web server to use favorites.");
    return;
  }

  const script = document.currentScript;
  const { eventSlug } = script.dataset;
  const key = `${eventSlug}_favs`;
  const exportPath = new URL("../", script.src).pathname;
  const legacyPrefix = `fahrplan-favorites:${exportPath}:`;
  const days = document.querySelectorAll("[data-favorite-day]");
  const buttons = document.querySelectorAll("button[data-favorite-btn]");
  const navigation = document.querySelectorAll("[data-favorites-nav]");
  const counts = document.querySelectorAll("[data-favorite-count]");
  const hubLink = document.querySelector("a[data-import-profile-favorites]");
  const removeAll = document.querySelector("button[data-remove-all-favorites]");
  const calendarData = document.getElementById("favorites-ical");
  const download = calendarData && document.querySelector("button[data-ical-download]");
  const calendar = download && JSON.parse(calendarData.textContent);

  function render(favorites) {
    for (const button of buttons) {
      const saved = favorites.has(button.dataset.favoriteBtn);
      const label = saved ? "Remove from my schedule" : "Save to my schedule";
      button.setAttribute("aria-pressed", String(saved));
      button.setAttribute("aria-label", label);
      button.title = label;
      button.querySelector("i").className = saved ? "bi bi-bookmark-fill" : "bi bi-bookmark";
      button.hidden = false;
    }
    for (const item of navigation) item.hidden = false;
    for (const count of counts) {
      count.textContent = favorites.size;
      count.hidden = favorites.size === 0;
    }
    let hasSavedEvents = false;
    for (const day of days) {
      day.hidden = true;
      for (const card of day.querySelectorAll("[data-kind='session']")) {
        card.hidden = !favorites.has(card.dataset.session);
        if (!card.hidden) day.hidden = false;
      }
      hasSavedEvents ||= !day.hidden;
    }
    if (empty) empty.hidden = hasSavedEvents;
    if (removeAll) removeAll.hidden = favorites.size === 0;
    if (download) download.hidden = !calendar.events.some(([code]) => favorites.has(code));
    if (hubLink) {
      const url = new URL(hubLink.href);
      const selection = new URLSearchParams({
        halfnarp: "v1",
        c: eventSlug,
        ids: [...favorites].join(","),
      });
      url.hash = favorites.size ? selection.toString() : "";
      hubLink.href = url.href;
      hubLink.hidden = favorites.size === 0;
    }
  }

  function loadFavorites() {
    const stored = localStorage.getItem(key);
    let codes;
    try {
      codes = JSON.parse(stored ?? "[]");
    } catch {
      codes = null;
    }
    if (!Array.isArray(codes)) {
      localStorage.setItem(key, "[]");
      return new Set();
    }
    return new Set(codes.filter((code) => typeof code === "string" && code.length > 0));
  }

  function update({ code, clear = false } = {}) {
    try {
      const favorites = loadFavorites();
      const legacyKeys = Object.keys(localStorage).filter((name) => name.startsWith(legacyPrefix));
      for (const legacyKey of legacyKeys) favorites.add(legacyKey.slice(legacyPrefix.length));
      if (clear) favorites.clear();
      else if (code) {
        if (favorites.has(code)) favorites.delete(code);
        else favorites.add(code);
      }
      if (clear || code || legacyKeys.length) {
        localStorage.setItem(key, JSON.stringify([...favorites]));
        for (const legacyKey of legacyKeys) localStorage.removeItem(legacyKey);
      }
      render(favorites);
      showStatus("");
    } catch {
      showStatus("Could not access saved events. Check your browser storage settings.");
    }
  }

  window.addEventListener("storage", (event) => {
    if (event.key === null || event.key === key) update();
  });
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) update();
  });
  document.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-favorite-btn]");
    if (button) update({ code: button.dataset.favoriteBtn });
  });
  removeAll?.addEventListener("click", () => {
    if (window.confirm(removeAll.dataset.confirmMessage)) update({ clear: true });
  });
  download?.addEventListener("click", () => {
    try {
      const favorites = loadFavorites();
      const events = calendar.events
        .filter(([code]) => favorites.has(code))
        .map(([, entry]) => entry);
      if (!events.length) return;
      const file = new Blob([calendar.header, ...events, "END:VCALENDAR\r\n"], {
        type: "text/calendar;charset=utf-8",
      });
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = calendar.filename;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      showStatus("Could not download the calendar.");
    }
  });
  update();
})();
