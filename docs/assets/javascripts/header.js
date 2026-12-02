// The header (overrides/partials/header.html) stays in place while instant
// navigation swaps the page below it, so it would keep the first page's
// relative links and current section. This makes the links absolute once,
// and underlines the right section on every page.
(function () {
  const header = document.querySelector(".gq-header");
  if (!header) return;

  // Resolved against the page they were built for, so they work from any page
  for (const link of header.querySelectorAll("a[href]")) {
    link.setAttribute("href", link.href);
  }
  const root = new URL(header.dataset.root, location.href).href;
  const sections = [...header.querySelectorAll(".gq-header__link[data-pages]")];
  const fallback = header.querySelector("[data-default]") || sections[0];

  // The section with a page whose path is the longest prefix of this one's,
  // so a dataset's page is in Data although only Data's index pages are in
  // the navigation. A page in none of them is in Docs.
  function markCurrent() {
    const path = location.href.startsWith(root) ? location.href.slice(root.length) : "";
    let current = fallback;
    let longest = -1;
    for (const link of sections) {
      for (const page of (link.dataset.pages || "").split(" ")) {
        if (path.startsWith(page) && page.length > longest) {
          current = link;
          longest = page.length;
        }
      }
    }
    for (const link of sections) {
      if (link === current) link.setAttribute("aria-current", "true");
      else link.removeAttribute("aria-current");
    }
  }

  // The Account menu's Theme items mark the checked option of the theme's
  // hidden form, which the theme leaves unchecked on load: check the saved
  // one (System until one is chosen), without firing a change.
  const saved = typeof __md_get === "function" ? __md_get("__palette") : null;
  const option = document.getElementById(`__palette_${(saved && saved.index) || 0}`);
  if (option) option.checked = true;

  // The Account menu, a <details>: closed by a click outside it, Escape, or
  // moving to another page (the header stays open across instant navigation)
  const account = header.querySelector(".gq-account");
  function closeAccount() {
    if (account) account.open = false;
  }
  document.addEventListener("click", (event) => {
    if (account && !account.contains(event.target)) closeAccount();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && account && account.open) {
      closeAccount();
      account.querySelector("summary").focus();
    }
  });

  // The search box at the top of each page opens the theme's search, whose
  // own button is hidden in the header (Ctrl+K opens it too)
  const searchTemplate = document.getElementById("gq-page-search");
  const mac = /Mac|iPhone|iPad/.test(navigator.platform);
  function addSearch() {
    const content = document.querySelector(".md-content__inner");
    if (!searchTemplate || !content || content.querySelector(".gq-page-search")) return;
    const box = searchTemplate.content.firstElementChild.cloneNode(true);
    if (mac) box.querySelector(".gq-page-search__key").textContent = "⌘ K";
    box.addEventListener("click", () => document.querySelector(".md-search__button").click());
    content.prepend(box);
  }

  // Instant navigation takes over clicks on any link listed in /sitemap.xml,
  // and on the app's domain that is the app's sitemap (/, /stats). Swapping
  // an app page in as if it were a docs page shows its bare HTML shell, with
  // only "Skip to content", until a reload. A target makes the theme leave a
  // link alone, so every link outside the docs gets one: an ordinary load.
  const docsPage = /^(about|docs|updates)(\/|$)/;
  function loadAppLinksNormally() {
    for (const link of document.querySelectorAll("a[href]:not([target])")) {
      if (link.origin !== location.origin) continue;
      const path = link.href.startsWith(root) ? link.href.slice(root.length) : link.pathname;
      if (!docsPage.test(path)) link.target = "_self";
    }
  }

  function onPage() {
    loadAppLinksNormally();
    markCurrent();
    closeAccount();
    addSearch();
  }
  // With instant navigation, document$ emits on each page; without it, once.
  if (typeof document$ !== "undefined") document$.subscribe(onPage);
  else onPage();
})();
