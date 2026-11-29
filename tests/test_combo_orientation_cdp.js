/**
 * Real Headless Chrome CDP Verification:
 * Ensures paired Matching Combos remain side-by-side across all screen
 * orientations (portrait & landscape, narrow mobile, tablet, desktop)
 * and resist toggleGridStyle() mutations.
 */
const http = require('http');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');
const { pathToFileURL } = require('url');

const CHROME_CANDIDATES = [
    process.env.CHROME_PATH,
    'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
].filter(Boolean);

function findChrome() {
    const found = CHROME_CANDIDATES.find(p => fs.existsSync(p));
    if (!found) {
        throw new Error('Google Chrome binary not found for headless CDP test.');
    }
    return found;
}

function fetchJson(url) {
    return new Promise((resolve, reject) => {
        http.get(url, (res) => {
            let data = '';
            res.on('data', chunk => { data += chunk; });
            res.on('end', () => {
                try { resolve(JSON.parse(data)); } catch (e) { reject(e); }
            });
        }).on('error', reject);
    });
}

async function waitForPageTarget(port) {
    const deadline = Date.now() + 12000;
    while (Date.now() < deadline) {
        try {
            const list = await fetchJson(`http://127.0.0.1:${port}/json/list`);
            const page = list.find(t => t.type === 'page' && t.webSocketDebuggerUrl);
            if (page) return page;
        } catch {
            // Chrome still booting
        }
        await new Promise(r => setTimeout(r, 200));
    }
    throw new Error('Timed out waiting for Chrome DevTools Protocol target');
}

class CDPClient {
    constructor(wsUrl) {
        this.ws = new WebSocket(wsUrl);
        this.nextId = 1;
        this.pending = new Map();
    }

    async connect() {
        await new Promise((resolve, reject) => {
            this.ws.addEventListener('open', resolve, { once: true });
            this.ws.addEventListener('error', reject, { once: true });
        });
        this.ws.addEventListener('message', (event) => {
            const msg = JSON.parse(event.data);
            if (msg.id && this.pending.has(msg.id)) {
                const { resolve, reject } = this.pending.get(msg.id);
                this.pending.delete(msg.id);
                if (msg.error) reject(new Error(msg.error.message || JSON.stringify(msg.error)));
                else resolve(msg.result);
            }
        });
    }

    send(method, params = {}) {
        const id = this.nextId++;
        return new Promise((resolve, reject) => {
            this.pending.set(id, { resolve, reject });
            this.ws.send(JSON.stringify({ id, method, params }));
        });
    }

    async eval(expression) {
        const res = await this.send('Runtime.evaluate', {
            expression,
            awaitPromise: true,
            returnByValue: true,
        });
        if (res.exceptionDetails) {
            throw new Error(`Runtime exception: ${JSON.stringify(res.exceptionDetails)}`);
        }
        return res.result ? res.result.value : undefined;
    }

    close() {
        try { this.ws.close(); } catch {}
    }
}

async function main() {
    const chromePath = findChrome();
    const indexPath = path.resolve(__dirname, '..', 'index.html');
    const targetUrl = pathToFileURL(indexPath).href;
    const port = 9224 + Math.floor(Math.random() * 200);
    const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'lumina-combo-cdp-'));

    const chrome = spawn(chromePath, [
        '--headless=new',
        '--disable-gpu',
        '--no-first-run',
        '--no-default-browser-check',
        '--allow-file-access-from-files',
        `--remote-debugging-port=${port}`,
        `--user-data-dir=${userDataDir}`,
        targetUrl,
    ], { stdio: 'ignore' });

    let client = null;
    try {
        const page = await waitForPageTarget(port);
        client = new CDPClient(page.webSocketDebuggerUrl);
        await client.connect();
        await client.send('Page.enable');
        await client.send('Runtime.enable');
        await client.send('Emulation.setFocusEmulationEnabled', { enabled: true });

        // Wait until allWallpapers populates from wallpapers.js / JSON
        const loadedCount = await client.eval(`new Promise((resolve, reject) => {
            const deadline = Date.now() + 8000;
            const check = () => {
                if (typeof allWallpapers !== 'undefined' && Array.isArray(allWallpapers) && allWallpapers.length > 0) {
                    resolve(allWallpapers.length);
                    return;
                }
                if (Date.now() > deadline) reject(new Error('allWallpapers never populated'));
                else setTimeout(check, 100);
            };
            check();
        })`);
        if (!loadedCount || loadedCount < 2) {
            throw new Error(`Expected loaded catalog items, got ${loadedCount}`);
        }

        // Link two combo pairs via real pairing helpers and activate combos tab
        const setupInfo = await client.eval(`(() => {
            const phones = allWallpapers.filter(w => w.category === 'phone').slice(0, 2);
            const desktops = allWallpapers.filter(w => w.category === 'desktop').slice(0, 2);
            if (phones.length < 2 || desktops.length < 2) {
                throw new Error('Need at least 2 phone and 2 desktop wallpapers');
            }
            combos = [];
            saveComboPair(phones[0].id, desktops[0].id);
            saveComboPair(phones[1].id, desktops[1].id);
            switchCategory('combos');
            // Guard against Grid Layout Toggle corrupting combos grid
            toggleGridStyle();
            const grid = document.getElementById('wallpaperGrid');
            return {
                comboCount: combos.length,
                gridClass: grid ? grid.className : '',
                stripCount: document.querySelectorAll('.combo-pair-strip').length,
            };
        })()`);

        if (setupInfo.comboCount !== 2 || setupInfo.stripCount !== 2) {
            throw new Error(`Expected 2 rendered combo strips, got ${JSON.stringify(setupInfo)}`);
        }
        if (setupInfo.gridClass !== 'combos-showcase-grid') {
            throw new Error(`toggleGridStyle mutated combos grid class to: ${setupInfo.gridClass}`);
        }

        const viewports = [
            { name: 'Narrow Portrait Mobile', width: 320, height: 568, mobile: true },
            { name: 'Standard Portrait Mobile', width: 375, height: 812, mobile: true },
            { name: 'Landscape Mobile', width: 812, height: 375, mobile: true },
            { name: 'Portrait Tablet', width: 768, height: 1024, mobile: false },
            { name: 'Landscape Desktop', width: 1280, height: 800, mobile: false },
        ];

        for (const vp of viewports) {
            await client.send('Emulation.setDeviceMetricsOverride', {
                width: vp.width,
                height: vp.height,
                deviceScaleFactor: vp.mobile ? 2 : 1,
                mobile: vp.mobile,
            });
            await new Promise(r => setTimeout(r, 120));

            const report = await client.eval(`(() => {
                const cards = Array.from(document.querySelectorAll('#wallpaperGrid .combo-card'));
                const strips = Array.from(document.querySelectorAll('#wallpaperGrid .combo-pair-strip'));
                const results = strips.map((strip) => {
                    const phone = strip.querySelector('[data-combo-role="phone"] .combo-slot-frame');
                    const desktop = strip.querySelector('[data-combo-role="desktop"] .combo-slot-frame');
                    const pRect = phone.getBoundingClientRect();
                    const dRect = desktop.getBoundingClientRect();
                    const stripStyle = getComputedStyle(strip);
                    return {
                        stripDisplay: stripStyle.display,
                        phoneLeft: pRect.left,
                        phoneRight: pRect.right,
                        phoneTop: pRect.top,
                        phoneBottom: pRect.bottom,
                        phoneWidth: pRect.width,
                        phoneHeight: pRect.height,
                        desktopLeft: dRect.left,
                        desktopRight: dRect.right,
                        desktopTop: dRect.top,
                        desktopBottom: dRect.bottom,
                        desktopWidth: dRect.width,
                        desktopHeight: dRect.height,
                        sideBySide: pRect.right <= dRect.left + 1,
                        verticalOverlap: Math.min(pRect.bottom, dRect.bottom) > Math.max(pRect.top, dRect.top),
                    };
                });
                const cardTops = cards.map(c => Math.round(c.getBoundingClientRect().top));
                const cardWidths = cards.map(c => Math.round(c.getBoundingClientRect().width));
                const gridRect = document.getElementById('wallpaperGrid').getBoundingClientRect();
                return {
                    viewportWidth: window.innerWidth,
                    viewportHeight: window.innerHeight,
                    scrollWidth: document.documentElement.scrollWidth,
                    gridRight: Math.round(gridRect.right),
                    cardCount: cards.length,
                    cardTops,
                    cardWidths,
                    strips: results,
                };
            })()`);

            if (report.scrollWidth > report.viewportWidth + 1) {
                throw new Error(`${vp.name}: horizontal overflow (scroll=${report.scrollWidth} > inner=${report.viewportWidth})`);
            }
            if (vp.width >= 540 && (report.viewportWidth > vp.width + 1 || report.scrollWidth > vp.width + 1)) {
                throw new Error(`${vp.name}: unexpected horizontal expansion (${report.scrollWidth} > ${vp.width})`);
            }
            if (report.cardWidths.some(w => w > vp.width)) {
                throw new Error(`${vp.name}: combo card exceeded target viewport width ${vp.width}: ${JSON.stringify(report.cardWidths)}`);
            }
            if (report.strips.length !== 2) {
                throw new Error(`${vp.name}: expected 2 strips, got ${report.strips.length}`);
            }
            for (const s of report.strips) {
                if (s.stripDisplay !== 'grid') {
                    throw new Error(`${vp.name}: expected display:grid, got ${s.stripDisplay}`);
                }
                if (s.phoneWidth < 60 || s.phoneHeight < 60 || s.desktopWidth < 80 || s.desktopHeight < 40) {
                    throw new Error(`${vp.name}: collapsed combo frame geometry: ${JSON.stringify(s)}`);
                }
                if (!s.sideBySide || !s.verticalOverlap) {
                    throw new Error(`${vp.name}: combo pair did NOT remain side-by-side: ${JSON.stringify(s)}`);
                }
            }
            // In landscape mobile/tablet/desktop (>=540px wide), verify two combo cards sit beside each other in row 1
            if (vp.width >= 540 && report.cardTops[0] !== report.cardTops[1]) {
                throw new Error(`${vp.name}: expected combo cards side-by-side on wider/landscape viewport, got tops=${JSON.stringify(report.cardTops)}`);
            }
            console.log(`[PASS] ${vp.name} (${vp.width}x${vp.height}): ${report.strips.length} side-by-side pairs, cardWidths=${JSON.stringify(report.cardWidths)}, scrollWidth=${report.scrollWidth}`);
        }

        console.log('ALL MULTI-ORIENTATION COMBO LAYOUT CHECKS PASSED');
    } finally {
        if (client) {
            try { await client.send('Browser.close'); } catch {}
            client.close();
        }
        try { chrome.kill(); } catch {}
        for (let attempt = 0; attempt < 5; attempt++) {
            try {
                fs.rmSync(userDataDir, { recursive: true, force: true });
                break;
            } catch {
                await new Promise(r => setTimeout(r, 150));
            }
        }
    }
}

main().catch((err) => {
    console.error('COMBO ORIENTATION CDP TEST FAILED:', err);
    process.exit(1);
});
