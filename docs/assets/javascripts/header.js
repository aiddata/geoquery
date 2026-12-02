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
  const themeSub = header.querySelector(".gq-account__sub");
  const themeTrigger = header.querySelector(".gq-account__sub-trigger");
  function setThemeOpen(open) {
    if (!themeSub) return;
    themeSub.classList.toggle("is-open", open);
    themeTrigger.setAttribute("aria-expanded", String(open));
  }
  function closeAccount() {
    if (account) account.open = false;
    setThemeOpen(false);
  }
  if (themeTrigger) {
    themeTrigger.addEventListener("click", () => setThemeOpen(!themeSub.classList.contains("is-open")));
  }

  // A choice of theme is the app's too (its gq-theme; System is no entry),
  // and closes the menu, as choosing one there does
  for (const input of document.querySelectorAll("input[name=__palette]")) {
    input.addEventListener("change", () => {
      const theme = ["system", "light", "dark"][Number(input.id.split("_").pop())];
      try {
        if (theme === "light" || theme === "dark") localStorage.setItem("gq-theme", theme);
        else localStorage.removeItem("gq-theme");
      } catch (error) {
        // Storage blocked: the theme still changes for this page
      }
      closeAccount();
    });
  }

  // Signed in or not, from the app's session (django-allauth headless, as in
  // frontend/src/lib/allauth.ts). Signed-out items show until it answers.
  const API = "/api/_allauth/browser/v1";
  function csrfCookie() {
    const match = document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);
    return match ? decodeURIComponent(match[1]) : "";
  }
  async function csrfToken() {
    if (!csrfCookie()) await fetch("/api/auth/csrf/", { credentials: "same-origin" });
    return csrfCookie();
  }
  if (account) {
    fetch(`${API}/auth/session`, { credentials: "same-origin" })
      .then((response) => (response.ok ? response.json() : null))
      .then((session) => {
        const user = session && session.data && session.data.user;
        if (!user) return;
        account.querySelector(".gq-account__email").textContent = user.email || "";
        for (const part of account.querySelectorAll(".gq-account__signed-in")) part.hidden = false;
        account.querySelector(".gq-account__signed-out").hidden = true;
      })
      .catch(() => {});

    // GitHub sign-in, back to this page after: a real form POST, since the
    // answer is a redirect to github.com
    account.querySelector("[data-sign-in]").addEventListener("click", async () => {
      const form = document.createElement("form");
      form.method = "POST";
      form.action = `${API}/auth/provider/redirect`;
      const fields = {
        provider: "github",
        process: "login",
        callback_url: `${location.origin}/account/provider/callback?next=${encodeURIComponent(location.pathname)}`,
        csrfmiddlewaretoken: await csrfToken(),
      };
      for (const [name, value] of Object.entries(fields)) {
        const input = document.createElement("input");
        input.type = "hidden";
        input.name = name;
        input.value = value;
        form.append(input);
      }
      document.body.append(form);
      form.submit();
    });

    account.querySelector("[data-sign-out]").addEventListener("click", async () => {
      await fetch(`${API}/auth/session`, {
        method: "DELETE",
        credentials: "same-origin",
        headers: { "X-CSRFToken": await csrfToken() },
      }).catch(() => {});
      location.reload();
    });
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

  // The search boxes open the theme's search, whose own button is hidden in
  // the header (Ctrl+K opens it too). On wide screens the box is at the top
  // of the sidebar (overrides/partials/nav.html); narrower, where the sidebar
  // is the menu, one at the top of the page takes its place (geoquery.css
  // shows one or the other). Instant navigation swaps both, so they're wired
  // up on every page.
  const searchTemplate = document.getElementById("gq-page-search");
  const mac = /Mac|iPhone|iPad/.test(navigator.platform);
  function addSearch() {
    const content = document.querySelector(".md-content__inner");
    if (searchTemplate && content && !content.querySelector(".gq-page-search")) {
      content.prepend(searchTemplate.content.firstElementChild.cloneNode(true));
    }
    for (const box of document.querySelectorAll(".gq-page-search:not([data-gq-wired])")) {
      box.dataset.gqWired = "";
      if (mac) box.querySelector(".gq-page-search__key").textContent = "⌘ K";
      box.addEventListener("click", () => document.querySelector(".md-search__button").click());
    }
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
