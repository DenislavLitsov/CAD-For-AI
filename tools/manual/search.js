// The site uses the same English worker and index for HTTP and direct file access.
// The build replaces the placeholder with the local worker as a JSON string.
(() => {
  if (location.protocol !== "file:") return;
  // The theme checks alternate language sitemaps over HTTP. Our Markdown
  // companion is a format of the same page. Keep the link visible in the
  // HTML source and restore it after the theme's initial document scan.
  const link = document.head.querySelector('link[rel="alternate"][type="text/markdown"]');
  if (link) {
    link.remove();
    window.addEventListener("load", () => document.head.append(link), { once: true });
  }
  const settings = document.getElementById("__config");
  const config = JSON.parse(settings.textContent);
  const local = URL.createObjectURL(new Blob([__BUNDLED_WORKER__], { type: "text/javascript" }));
  config.search = local;
  settings.textContent = JSON.stringify(config);
  window.addEventListener("pagehide", (event) => {
    if (!event.persisted) URL.revokeObjectURL(local);
  });
})();
