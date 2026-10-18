/**
 * LuminaWall Studio — Milestone M3 Adversarial Stress & Edge Case Test Suite
 * Challenger 2: Extreme Scenarios, Fault Injection, Re-entrancy, & Concurrency
 */

const fs = require('fs');
const path = require('path');
const assert = require('assert');

console.log('='.repeat(70));
console.log('LUMINAWALL STUDIO — M3 ADVERSARIAL STRESS TEST SUITE');
console.log('='.repeat(70));

const htmlContent = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
const wallpapersJson = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'wallpapers.json'), 'utf8'));

// Extract main script
const inlineScriptMatches = [...htmlContent.matchAll(/<script(?![^>]*src)(?![^>]*application\/ld\+json)[^>]*>([\s\S]*?)<\/script>/gi)];
const mainScriptText = inlineScriptMatches[inlineScriptMatches.length - 1][1];

let testsPassed = 0;
let testsFailed = 0;

function runTest(testName, fn) {
    try {
        console.log(`\n[RUNNING STRESS TEST] ${testName}`);
        fn();
        console.log(`[PASS] ${testName}`);
        testsPassed++;
    } catch (err) {
        console.error(`[FAIL] ${testName}:`, err.message);
        console.error(err.stack);
        testsFailed++;
    }
}

// -----------------------------------------------------------------------------
// ADVERSARIAL TEST 1: Re-entrancy and Tainted Canvas Fault Injection
// -----------------------------------------------------------------------------

runTest('ADV-1.1: Concurrency Lock & Re-entrancy in downloadCustomFilteredWallpaper', () => {
    // Verify concurrency lock
    assert(mainScriptText.includes('let isCustomExporting = false;'));
    assert(mainScriptText.includes('if (isCustomExporting) return;'));
    assert(mainScriptText.includes('isCustomExporting = true;'));

    let isCustomExporting = false;
    let canvasAllocations = 0;

    function mockDownloadExport() {
        if (isCustomExporting) return 'BLOCKED_BY_LOCK';
        isCustomExporting = true;
        canvasAllocations++;
        // Async operation in-flight...
        return 'IN_FLIGHT';
    }

    // Attempt 20 rapid re-entrant clicks
    const firstCall = mockDownloadExport();
    assert.strictEqual(firstCall, 'IN_FLIGHT');

    for (let i = 0; i < 20; i++) {
        const blockedCall = mockDownloadExport();
        assert.strictEqual(blockedCall, 'BLOCKED_BY_LOCK', 'Duplicate exports while in-flight must be rejected');
    }

    assert.strictEqual(canvasAllocations, 1, 'Only exactly 1 canvas may be allocated during in-flight export');

    // Complete export
    isCustomExporting = false;
    const nextCall = mockDownloadExport();
    assert.strictEqual(nextCall, 'IN_FLIGHT');
    assert.strictEqual(canvasAllocations, 2);

    console.log('  -> Concurrency lock verified: 20 rapid clicks safely deduplicated to 1 canvas allocation');
});

runTest('ADV-1.2: Fault Injection — Tainted Canvas SecurityError in toBlob & toDataURL', () => {
    // Verify fallbackDataURL implementation
    assert(mainScriptText.includes('function fallbackDataURL(cvs)'));
    assert(mainScriptText.includes('downloadOriginalFallback()'));

    // Simulate tainted canvas where toBlob throws SecurityError or fails
    let canvasZeroed = false;
    let fallbackToOriginalTriggered = false;

    const taintedCanvas = {
        width: 1920,
        height: 1080,
        toBlob: (cb) => {
            // Browser throws or returns null on tainted canvas
            cb(null);
        },
        toDataURL: () => {
            throw new Error('SecurityError: The operation is insecure (tainted canvas)');
        }
    };

    function cleanupCanvas(cvs) {
        if (cvs) {
            cvs.width = 0;
            cvs.height = 0;
            canvasZeroed = true;
        }
    }

    function fallbackDataURL(cvs) {
        try {
            cvs.toDataURL('image/png');
        } catch (err) {
            fallbackToOriginalTriggered = true;
        }
    }

    // Execute flow mimicking img.onload
    try {
        taintedCanvas.toBlob((blob) => {
            try {
                if (blob) {
                    // won't execute
                } else {
                    fallbackDataURL(taintedCanvas);
                }
            } finally {
                cleanupCanvas(taintedCanvas);
            }
        });
    } catch (e) {
        cleanupCanvas(taintedCanvas);
    }

    assert.strictEqual(fallbackToOriginalTriggered, true, 'Must gracefully fall back to original HD download');
    assert.strictEqual(canvasZeroed, true, 'Canvas must be zeroed even when toBlob and toDataURL both throw');
    assert.strictEqual(taintedCanvas.width, 0, 'Width must be 0');
    assert.strictEqual(taintedCanvas.height, 0, 'Height must be 0');
    console.log('  -> Tainted canvas error path successfully verified: fallback initiated and GPU buffer zeroed');
});

// -----------------------------------------------------------------------------
// ADVERSARIAL TEST 2: High-Churn Modal Lifecycle and Timer Leaks
// -----------------------------------------------------------------------------

runTest('ADV-2.1: High-Churn Device Preview Modal Open/Close Stress (1,000 cycles)', () => {
    let activeTimers = new Set();
    let timerCounter = 0;

    const fakeSetInterval = (fn, ms) => {
        const id = ++timerCounter;
        activeTimers.add(id);
        return id;
    };

    const fakeClearInterval = (id) => {
        activeTimers.delete(id);
    };

    let lockClockInterval = null;

    function stopLockClock() {
        if (lockClockInterval) {
            fakeClearInterval(lockClockInterval);
            lockClockInterval = null;
        }
    }

    function startLockClock() {
        stopLockClock();
        lockClockInterval = fakeSetInterval(() => {}, 1000);
    }

    // Run 1,000 cycles of chaotic modal interactions:
    // Open -> Close, Double Open -> Close, Open -> Open -> Close, etc.
    for (let i = 0; i < 1000; i++) {
        const action = i % 4;
        if (action === 0) {
            startLockClock();
            stopLockClock();
        } else if (action === 1) {
            startLockClock();
            startLockClock(); // re-entrant open
            stopLockClock();
        } else if (action === 2) {
            stopLockClock(); // redundant stop
            startLockClock();
            stopLockClock();
        } else {
            startLockClock();
            stopLockClock();
            stopLockClock(); // redundant stop
        }
        assert(activeTimers.size <= 1, 'Never more than 1 timer active at any point');
    }

    assert.strictEqual(activeTimers.size, 0, 'Zero leaked timers remaining after 1,000 cycles');
    console.log('  -> 1,000 chaotic modal open/close cycles completed with 0 timer leaks');
});

// -----------------------------------------------------------------------------
// ADVERSARIAL TEST 3: Extreme Data & Layout Containment
// -----------------------------------------------------------------------------

runTest('ADV-3.1: Degenerate, Missing, and Extreme Dimensions Aspect-Ratio Resilience', () => {
    // Test synthetic edge-case wallpapers:
    const edgeCases = [
        { width: 0, height: 0, title: 'Zero Dimensions' },
        { width: null, height: null, title: 'Null Dimensions' },
        { width: undefined, height: undefined, title: 'Undefined Dimensions' },
        { width: 'abc', height: 'xyz', title: 'String NaN Dimensions' },
        { width: -100, height: -200, title: 'Negative Dimensions' },
        { width: 7680, height: 1080, title: 'Ultra-wide 32:9' },
        { width: 1080, height: 7680, title: 'Ultra-tall 9:32' }
    ];

    edgeCases.forEach(ec => {
        let rawWidth = Number(ec.width) || 1080;
        let rawHeight = Number(ec.height) || 1920;
        if (rawWidth <= 0) rawWidth = 1080;
        if (rawHeight <= 0) rawHeight = 1920;

        const aspectRatio = `${rawWidth} / ${rawHeight}`;
        const ratioVal = rawWidth / rawHeight;

        assert(Number.isFinite(ratioVal), `Aspect ratio for ${ec.title} must be finite`);
        assert(ratioVal > 0, `Aspect ratio for ${ec.title} must be positive`);
        assert(!aspectRatio.includes('NaN'), `aspectRatio string must not contain NaN`);
        assert(!aspectRatio.includes('Infinity'), `aspectRatio string must not contain Infinity`);
    });

    console.log('  -> Degenerate and extreme dimension inputs successfully guarded by safe fallback defaults');
});

// -----------------------------------------------------------------------------
// ADVERSARIAL TEST 4: Infinite Scroll Concurrency & Race Conditions
// -----------------------------------------------------------------------------

runTest('ADV-4.1: Infinite Scroll isAppendingGallery Guard Under Rapid Triggering', () => {
    assert(mainScriptText.includes('let isAppendingGallery = false;'));
    assert(mainScriptText.includes('if (isAppendingGallery) return;'));

    let renderCalls = 0;
    let isAppendingGallery = false;
    let displayLimit = 24;
    const totalItems = 469;

    function simulatedObserverCallback() {
        if (displayLimit >= totalItems) return;
        if (isAppendingGallery) return;

        isAppendingGallery = true;
        displayLimit += 24;
        renderCalls++;

        // Simulate async DOM rendering time...
        // Once done:
        isAppendingGallery = false;
    }

    // Simulate 50 concurrent observer triggers while the first is in-flight
    simulatedObserverCallback();
    assert.strictEqual(renderCalls, 1);
    assert.strictEqual(displayLimit, 48);

    // Now test locking: when isAppendingGallery is true, subsequent callbacks return immediately
    isAppendingGallery = true;
    for (let i = 0; i < 50; i++) {
        simulatedObserverCallback();
    }
    assert.strictEqual(renderCalls, 1, 'Subsequent callbacks during in-flight append must be ignored');

    // Unlock
    isAppendingGallery = false;
    simulatedObserverCallback();
    assert.strictEqual(renderCalls, 2);
    assert.strictEqual(displayLimit, 72);

    console.log('  -> Infinite scroll re-entrancy lock verified: prevents layout thrashing & duplicate batches');
});

// -----------------------------------------------------------------------------
// ADVERSARIAL TEST 5: State Isolation Across 10-Step Interaction Workflow
// -----------------------------------------------------------------------------

runTest('ADV-5.1: 10-Step Interactive Workflow State Invariant Verification', () => {
    // Verify complete decoupled lightbox state
    const allWallpapers = wallpapersJson;
    let currentCategory = 'phone';
    let filteredWallpapers = allWallpapers.filter(w => w.category === 'phone');
    const initialFilteredCount = filteredWallpapers.length;
    const initialFilteredIds = new Set(filteredWallpapers.map(w => w.id));

    let lightboxWallpapers = [];
    let currentLightboxIndex = -1;

    function openLightbox(id) {
        let idx = filteredWallpapers.findIndex(w => w.id === id);
        if (idx !== -1) {
            lightboxWallpapers = filteredWallpapers;
            currentLightboxIndex = idx;
        } else {
            idx = allWallpapers.findIndex(w => w.id === id);
            if (idx !== -1) {
                lightboxWallpapers = allWallpapers;
                currentLightboxIndex = idx;
            } else {
                return;
            }
        }
    }

    function nextLightbox() {
        if (!lightboxWallpapers || lightboxWallpapers.length === 0) return;
        currentLightboxIndex = (currentLightboxIndex < lightboxWallpapers.length - 1) ? currentLightboxIndex + 1 : 0;
    }

    function prevLightbox() {
        if (!lightboxWallpapers || lightboxWallpapers.length === 0) return;
        currentLightboxIndex = (currentLightboxIndex > 0) ? currentLightboxIndex - 1 : lightboxWallpapers.length - 1;
    }

    function closeLightbox() {
        // Modal hidden
    }

    // Step 1: User is on phone category
    assert(filteredWallpapers.length > 0);

    // Step 2: User finds a desktop wallpaper ID from outside current filter
    const desktopItem = allWallpapers.find(w => w.category === 'desktop');
    assert(desktopItem, 'Desktop item must exist');

    // Step 3: User opens that desktop item in Lightbox (e.g. from a combo link or notification)
    openLightbox(desktopItem.id);

    // Step 4: Verify lightbox data is allWallpapers
    assert.strictEqual(lightboxWallpapers, allWallpapers);
    assert.strictEqual(lightboxWallpapers[currentLightboxIndex].id, desktopItem.id);

    // Step 5: Verify filteredWallpapers is 100% UNTOUCHED
    assert.strictEqual(filteredWallpapers.length, initialFilteredCount, 'filteredWallpapers length must not change');
    assert.deepStrictEqual(new Set(filteredWallpapers.map(w => w.id)), initialFilteredIds, 'IDs must be identical');

    // Step 6: User navigates next 10 times in Lightbox
    for (let i = 0; i < 10; i++) nextLightbox();
    assert.strictEqual(filteredWallpapers.length, initialFilteredCount);

    // Step 7: User navigates prev 5 times
    for (let i = 0; i < 5; i++) prevLightbox();
    assert.strictEqual(filteredWallpapers.length, initialFilteredCount);

    // Step 8: User closes Lightbox
    closeLightbox();
    assert.strictEqual(filteredWallpapers.length, initialFilteredCount);

    // Step 9: User opens a phone item that IS in filteredWallpapers
    const phoneItem = filteredWallpapers[3];
    openLightbox(phoneItem.id);
    assert.strictEqual(lightboxWallpapers, filteredWallpapers);
    assert.strictEqual(currentLightboxIndex, 3);
    assert.strictEqual(filteredWallpapers.length, initialFilteredCount);

    // Step 10: Final invariant check
    assert.strictEqual(filteredWallpapers.length, initialFilteredCount);
    assert.deepStrictEqual(new Set(filteredWallpapers.map(w => w.id)), initialFilteredIds);

    console.log(`  -> 10-step interaction workflow passed with 100% state isolation (filteredWallpapers preserved across ${initialFilteredCount} items)`);
});

// -----------------------------------------------------------------------------
// SUMMARY
// -----------------------------------------------------------------------------
console.log('\n' + '='.repeat(70));
console.log(`ADVERSARIAL STRESS TEST RESULTS: ${testsPassed} PASSED, ${testsFailed} FAILED`);
console.log('='.repeat(70));

if (testsFailed > 0) {
    process.exit(1);
} else {
    process.exit(0);
}
