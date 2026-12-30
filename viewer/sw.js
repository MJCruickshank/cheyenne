const root = new URL(self.registration.scope)
const cacheName = 'cheyenne-briefing:' + encodeURIComponent(root.pathname) + ':1'
const key = new URL('.briefing', root).href

self.addEventListener('install', event => event.waitUntil(self.skipWaiting()))
self.addEventListener('activate', event => event.waitUntil(activate()))

async function activate() {
    if (await caches.match(key, {cacheName})) return self.clients.claim()
    return self.registration.unregister()
}

function unavailable(path) {
    const page = path === 'index.html'
    const body = page ? `<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cheyenne</title><h1>Cannot load the map</h1>
<p>Check the connection to the server.</p><a href="">Try again</a></html>` : null
    return new Response(body, {status: 503, headers: {
        'Cache-Control': 'private, no-store',
        'Content-Type': page ? 'text/html; charset=utf-8' : 'text/plain',
        'Content-Security-Policy': "default-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    }})
}

async function getFile(request, path) {
    try {
        return await fetch(request)
    } catch {}
    try {
        const saved = await caches.match(key, {cacheName})
        const assets = saved?.headers.get('X-Cheyenne-Assets')
        if (!assets || !/^assets\/[0-9a-f]{16}\/$/.test(assets)) return unavailable(path)
        const file = path === 'index.html' || path === 'manifest.webmanifest' ? assets + path : path
        if (!file.startsWith(assets)) return unavailable(path)
        const response = await caches.match(new URL(file, root).href, {cacheName})
        if (response) return response
    } catch {}
    return unavailable(path)
}

self.addEventListener('fetch', event => {
    const request = event.request
    if (request.method !== 'GET' || !request.destination) return
    const url = new URL(request.url)
    if (url.origin !== root.origin || !url.pathname.startsWith(root.pathname)) return
    const path = url.pathname.slice(root.pathname.length)
    const page = request.mode === 'navigate' && (path === '' || path === 'index.html')
    const asset = /^assets\/[0-9a-f]{16}\/(satellite\.min\.js|(notebook|products|orbits|trends|board|map-tools|app|airspace|regional|replay|airspace-map|traffic|maritime-registration|offline|i18n|track|inspect|nearby)\.js|(notebook|products|orbits|trends|board|map-tools|app|airspace|regional|replay|inspect|nearby)\.css|IBMPlexMono-500\.woff2|icon-(180|192)\.png)$/.test(path)
    if (page || asset || path === 'manifest.webmanifest') {
        event.respondWith(getFile(request, page ? 'index.html' : path))
    }
})
