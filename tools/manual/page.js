(() => {
  const panel = document.querySelector(".cad-page-tools");
  if (!panel) return;

  const source = panel.querySelector("[data-cad-source]");
  const message = panel.querySelector('[role="status"]');
  const fallback = panel.querySelector("textarea");
  const download = panel.querySelector("a[download]");
  if (location.protocol === "file:") {
    // File origins can be distinct even for adjacent files. Download the same
    // bytes from a local Blob and leave the Markdown alternate intact.
    const url = URL.createObjectURL(new Blob([source.content.textContent], { type: "text/markdown" }));
    download.download = download.getAttribute("href");
    download.href = url;
    window.addEventListener("pagehide", (event) => {
      if (!event.persisted) URL.revokeObjectURL(url);
    });
  }
  document.querySelector('.md-search[role="dialog"]')?.setAttribute("aria-label", "Search the manual");
  // The theme samples the text on keyup or focus. Pasting from the context menu,
  // dictation and clearing the search can change the value without a key event.
  const search = document.querySelector('[data-md-component="search-query"]');
  search?.addEventListener("input", (event) => {
    if (!event.isComposing) search.dispatchEvent(new Event("keyup"));
  });
  search?.addEventListener("compositionend", () => search.dispatchEvent(new Event("keyup")));
  window.addEventListener("load", () => {
    document.querySelectorAll("nav.md-code__nav").forEach((nav, i) => {
      nav.setAttribute("aria-label", "Code block " + (i + 1));
    });
    // Measure the wrappers together and update their hints on the next frame.
    // Changing layout in a ResizeObserver callback can obstruct other observers.
    const tables = new Map();
    let pending = false;
    const resize = new ResizeObserver(() => {
      if (pending) return;
      pending = true;
      requestAnimationFrame(() => {
        pending = false;
        const sizes = Array.from(tables.keys(), (wrap) => [wrap, wrap.scrollWidth > wrap.clientWidth + 1]);
        for (const [wrap, scrollable] of sizes) {
          if (scrollable) wrap.tabIndex = 0;
          else wrap.removeAttribute("tabindex");
          tables.get(wrap).hidden = !scrollable;
        }
      });
    });
    document.querySelectorAll(".md-typeset__scrollwrap").forEach((wrap, i) => {
      const tip = document.createElement("span");
      tip.hidden = true;
      tip.id = "cad-scroll-" + i;
      tip.className = "cad-scroll-hint";
      tip.textContent = "Scroll sideways to read all columns";
      wrap.before(tip);
      wrap.setAttribute("aria-describedby", tip.id);
      tables.set(wrap, tip);
      resize.observe(wrap);
    });
  });
  const controls = panel.querySelectorAll("button[data-cad-copy]");
  for (const button of controls) {
    button.hidden = false;
    button.addEventListener("click", async () => {
      if (button.hasAttribute("aria-disabled")) return;
      const markdown = button.dataset.cadCopy === "page";
      const text = markdown ? source.content.textContent : "cadforai docs " + panel.dataset.topic;
      message.textContent = "";
      fallback.hidden = true;
      for (const control of controls) control.setAttribute("aria-disabled", "true");
      try {
        await navigator.clipboard.writeText(text);
        message.textContent = markdown
          ? "Page copied as Markdown. Paste it into your AI client."
          : "Command copied. Run it in the CAD environment to read this topic.";
      } catch {
        fallback.value = text;
        fallback.hidden = false;
        fallback.setAttribute("aria-label", markdown ? "Page Markdown" : "Documentation command");
        fallback.focus();
        fallback.select();
        message.textContent = "Clipboard access is unavailable. Copy the selected text below.";
      } finally {
        for (const control of controls) control.removeAttribute("aria-disabled");
      }
    });
  }
})();
