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
  const root = header.querySelector(".gq-header__home").href;
  const sections = [...header.querySelectorAll(".gq-header__link")];

  // The section with a page whose path is the longest prefix of this one's,
  // so a dataset's page is in Data although only Data's index pages are in
  // the navigation. The home page's path is empty: anything else is in Docs.
  function markCurrent() {
    const path = location.href.startsWith(root) ? location.href.slice(root.length) : "";
    let current = sections[0];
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

  // With instant navigation, document$ emits on each page; without it, once.
  if (typeof document$ !== "undefined") document$.subscribe(markCurrent);
  else markCurrent();
})();
