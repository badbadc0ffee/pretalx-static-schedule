// Color scheme switch for the Fahrplan: html[data-color-scheme] is auto, light or dark,
// fahrplan.css reads it in its dark variant. Loaded in the head, before the first paint.
(() => {
  const key = "fahrplan-color-scheme";
  const schemes = ["auto", "light", "dark"];
  const root = document.documentElement;
  const localRoot = location.protocol === "file:" ? new URL("../", document.currentScript.src).href : null;
  root.dataset.colorScheme = "auto";
  try {
    const stored = localRoot ? new URL(location.href).searchParams.get("theme") : localStorage.getItem(key);
    if (schemes.includes(stored)) root.dataset.colorScheme = stored;
  } catch {
    // Storage can be blocked; the switch still works for this page.
  }

  function themeUrl(href) {
    const url = new URL(href);
    if (root.dataset.colorScheme !== "auto") {
      url.searchParams.set("theme", root.dataset.colorScheme);
    } else if (url.searchParams.has("theme")) {
      url.searchParams.delete("theme");
    }
    return url.href;
  }

  // Firefox stores preferences separately for each local file.
  function updateLocalLinks() {
    for (const link of document.querySelectorAll('a[href]:not([href^="#"]):not([download])')) {
      if (!link.href.startsWith(localRoot) || link.href.startsWith(`${localRoot}media/`)) continue;
      const url = new URL(link.href);
      if (url.pathname.endsWith("/")) url.pathname += "index.html";
      if (url.pathname.endsWith(".html")) {
        const href = themeUrl(url.href);
        if (href !== link.href) link.href = href;
      }
    }
  }

  if (localRoot) document.addEventListener("DOMContentLoaded", updateLocalLinks);

  document.addEventListener("click", (event) => {
    if (!event.target.closest(".fp-scheme-switch")) return;
    const next = schemes[(schemes.indexOf(root.dataset.colorScheme) + 1) % schemes.length];
    root.dataset.colorScheme = next;
    if (localRoot) {
      history.replaceState(null, "", themeUrl(location.href));
      updateLocalLinks();
      return;
    }
    try {
      if (next === "auto") {
        localStorage.removeItem(key);
      } else {
        localStorage.setItem(key, next);
      }
    } catch {
      // The scheme has already been applied, even if it can't be saved.
    }
  });
})();
