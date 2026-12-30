const bundle = new URL('./', import.meta.url)
const root = new URL('../../', bundle)
const worker = new URL('sw.js', root)
const prefix = 'cheyenne-briefing:' + encodeURIComponent(root.pathname) + ':'
const cacheName = prefix + '1'
const key = new URL('.briefing', root).href
const files = ['trends.js', 'trends.css',
            'satellite.min.js', 'orbits.js', 'orbits.css',
            'products.js', 'products.css',
            'notebook.js', 'notebook.css',
            'board.js', 'board.css', 'map-tools.js', 'map-tools.css',
            'airspace.js', 'airspace-map.js', 'airspace.css', 'regional.js', 'regional.css', 'replay.js', 'replay.css', 'app.js', 'traffic.js', 'maritime-registration.js', 'offline.js', 'i18n.js', 'app.css',
    'track.js', 'inspect.js', 'inspect.css', 'nearby.js', 'nearby.css', 'IBMPlexMono-500.woff2']

function message(en, es) {
    return new Error(document.documentElement.lang.startsWith('es') ? es : en)
}

function matches(data) {
    return data?.latest?.version === 1 && data?.snapshot?.version === 1 &&
        /^assets\/[0-9a-f]{16}\/$/.test(data.latest.assets) &&
        new URL(data.latest.assets, root).href === bundle.href
}

function supported() {
    return !document.documentElement.hasAttribute('data-dynamic') && window.isSecureContext && 'serviceWorker' in navigator && 'caches' in window &&
        new URL('./', location.href).href === root.href
}

export async function retireUnusedWorker() {
    if (!supported()) return
    try {
        const registration = await navigator.serviceWorker.getRegistration(root.href)
        if (registration?.scope !== root.href || registration.active?.scriptURL !== worker.href ||
            registration.installing || registration.waiting || await caches.match(key, {cacheName})) return
        await registration.unregister()
    } catch {}
}

async function registerWorker() {
    try {
        await navigator.serviceWorker.register(worker, {
            scope: root.href, updateViaCache: 'none'
        })
        const registration = await navigator.serviceWorker.ready
        return registration.scope === root.href
    } catch {
        return false
    }
}

async function download(url) {
    const response = await fetch(url, {
        credentials: 'same-origin', mode: 'same-origin', cache: 'no-store', redirect: 'error'
    })
    const type = response.headers.get('Content-Type') || ''
    if (response.status !== 200 || (url.pathname !== root.pathname + 'index.html' && /html/i.test(type))) {
        throw message('Cannot save the files.', 'No se pueden guardar los archivos.')
    }
    const headers = new Headers({'Cache-Control': 'private, no-store', 'Content-Type': type})
    for (const name of ['Content-Security-Policy', 'Referrer-Policy', 'X-Content-Type-Options']) {
        if (response.headers.has(name)) headers.set(name, response.headers.get(name))
    }
    return new Response(await response.arrayBuffer(), {headers})
}

export async function saveBriefing(data) {
    if (!matches(data)) {
        throw message('Reload the page.', 'Vuelva a cargar la p\u00e1gina.')
    }
    if (!supported()) {
        throw message('Offline use is not available.', 'No se puede usar sin conexi\u00f3n.')
    }
    const names = ['index.html', 'manifest.webmanifest', ...files]
    const responses = await Promise.all(names.map((name, i) => download(new URL(name, i < 2 ? root : bundle))))
    const doc = new DOMParser().parseFromString(await responses[0].clone().text(), 'text/html')
    const assets = [...doc.querySelectorAll('script[src], link[rel="stylesheet"]')]
        .map(node => new URL(node.getAttribute('src') || node.getAttribute('href'), root).href)
    const manifest = await responses[1].clone().json()
    if (!assets.includes(new URL('app.js', bundle).href) ||
        !assets.includes(new URL('app.css', bundle).href) ||
        assets.some(url => !url.startsWith(bundle.href)) ||
        manifest.icons?.some(icon => !new URL(icon.src, root).href.startsWith(bundle.href))) {
        throw message('Reload the page.', 'Vuelva a cargar la p\u00e1gina.')
    }
    for (const name of ['icon-180.png', 'icon-192.png']) {
        if (doc.querySelector(`img[src$="${name}"], link[href$="${name}"]`)) {
            names.push(name)
            responses.push(await download(new URL(name, bundle)))
        }
    }
    const cache = await caches.open(cacheName)
    const previous = await cache.match(key)
    const urls = names.map(name => new URL(name, bundle).href)
    for (const [i, url] of urls.entries()) await cache.put(url, responses[i])
    const events = data.snapshot.events.map(({track,track_altitudes_ft,...row}) => row)
    const {last_seen, ground, products, orbits, trends, detections, ...snapshot} = data.snapshot
    await cache.put(key, new Response(JSON.stringify({latest: data.latest, snapshot: {...snapshot,events}}), {
        headers: {'Content-Type': 'application/json', 'X-Cheyenne-Assets': data.latest.assets}
    }))
    if (!await registerWorker()) {
        if (previous) await cache.put(key, previous)
        else await clearBriefing()
        throw message('Offline use is not available.', 'No se puede usar sin conexi\u00f3n.')
    }
    for (const request of await cache.keys()) {
        if (request.url !== key && !urls.includes(request.url)) await cache.delete(request)
    }
    return true
}

export async function hasBriefing() {
    if (document.documentElement.hasAttribute('data-dynamic')) return false
    try {
        return Boolean(await caches.match(key, {cacheName}))
    } catch {
        return false
    }
}

export async function readBriefing() {
    if (document.documentElement.hasAttribute('data-dynamic')) return null
    try {
        const response = await caches.match(key, {cacheName})
        if (!response) return null
        const data = await response.json()
        return matches(data) ? data : null
    } catch {
        return null
    }
}

export async function clearBriefing() {
    if (!('caches' in window)) return
    for (const name of await caches.keys()) {
        if (name.startsWith(prefix)) await caches.delete(name)
    }
    await retireUnusedWorker()
}
