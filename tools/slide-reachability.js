// Playwright evaluate expression shared by live, file:// and staged checks.
// Scroll only an actual user-scrollable pane. A clipped bottom is a failure.
async (selector) => {
  await document.fonts.ready;
  await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
  const main = document.getElementById('chapter-main');
  const root = main.querySelector('.lecture-section:not([hidden])') || main;
  const footer = document.querySelector('.footerbar').getBoundingClientRect().top;
  const top = main.getBoundingClientRect().top;
  const issues = [];
  if (document.documentElement.scrollWidth > innerWidth + 3) issues.push('page width');
  if (innerWidth > 1000 && main.getBoundingClientRect().bottom > footer + 3) issues.push('footer overlap');
  for (const el of root.querySelectorAll(selector)) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    if (r.left < -2 || r.right > innerWidth + 2) {
      issues.push('width: ' + el.outerHTML.slice(0,100));
    }
    if (innerWidth <= 1000 || r.bottom <= footer + 2) continue;
    const moved = [];
    for (let a = el.parentElement; main.contains(a); a = a.parentElement) {
      if (!/^(auto|scroll)$/.test(getComputedStyle(a).overflowY) || a.scrollHeight <= a.clientHeight) continue;
      moved.push([a,a.scrollTop]);
      a.scrollTop += Math.max(0, el.getBoundingClientRect().bottom - a.getBoundingClientRect().bottom + 3);
    }
    const end = el.getBoundingClientRect().bottom;
    if (end > footer + 2 || end <= top) issues.push('unreachable: ' + el.outerHTML.slice(0,100));
    for (const [pane,pos] of moved) pane.scrollTop = pos;
  }
  return issues;
}
