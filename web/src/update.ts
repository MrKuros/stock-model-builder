/** A tab left open keeps running the code it loaded. Every few minutes, and when the tab comes back into view, ask the
 * server which build it serves now; when that differs, offer a reload (never reload by itself: an edit may be open). */
const BUILD = /\/assets\/index-[\w-]+\.js/

export function watchForUpdates(every = 5 * 60_000) {
  const mine = [...document.scripts].map(s => s.getAttribute('src') ?? '').find(s => BUILD.test(s))
  if (!mine) return // the dev server: no built assets to compare
  let shown = false
  const check = async () => {
    if (shown || document.visibilityState !== 'visible') return
    try {
      const html = await (await fetch('/', { cache: 'no-store' })).text()
      const live = html.match(BUILD)?.[0]
      if (live && !mine.endsWith(live)) { shown = true; show() }
    } catch { /* offline: try again later */ }
  }
  window.setInterval(check, every)
  document.addEventListener('visibilitychange', check)
}

function show() {
  const bar = document.createElement('div')
  bar.className = 'update-bar'
  bar.setAttribute('role', 'status')
  bar.innerHTML = '<span>A newer version of the app is available.</span>'
  const go = document.createElement('button')
  go.type = 'button'
  go.className = 'primary'
  go.textContent = 'Reload'
  go.onclick = () => location.reload()
  bar.append(go)
  document.body.append(bar)
}
