/* map-engine.js — Interactive map engine for OpenH2O.
   Reads a global MAP_CONFIG and auto-generates the layer panel, legend,
   MapLibre data layers, zoom-dependent labels, and popups.

   Requires (in load order): map-core.js (window.OH2O), maplibre-gl, MAP_CONFIG. */

(function() {
'use strict';

document.title = MAP_CONFIG.title;
var OH2O = window.OH2O || { switchBasemap: function(){}, basemapStyle: function(){ return { version:8, sources:{}, layers:[] }; } };

// ── How many features does THIS layer actually draw? ──
// The only place feature-counting arithmetic lives. Both the panel's count badge
// and the legend's include/exclude rule read it, so the two can never disagree
// with each other or with the map.
//
// Counting the whole SOURCE is wrong wherever two layers split one source:
// flowlines-rivers and flowlines-canals both read 'flowlines', and the sw/gw
// tie-line pair both read 'tie-lines'. `countFilter` narrows the source the same
// way each layer's MapLibre `filter` does, so mirror the layer's filter when you
// declare one — never invent a different rule.
//
//   { prop, val }         strict equality (the original form)
//   { prop, notVal }      strict INequality (e.g. two zone-type layers on
//                         'zones' — 'GSA Zones' is `val: 'management_area'`,
//                         'Subbasins and other areas' is everything else)
//   { prop, contains }    substring of the property's string value
//   { prop, notContains } NOT a substring of it
//
// A missing or null property is treated as the empty string, matching the
// ['coalesce', ['get', prop], ''] the flowline filters use: a river with no
// feature_type is not a canal, and it is not equal to anything either.
function countFeatures(layer, sourceCounts) {
    var feats = sourceCounts[layer.source || MAP_CONFIG.sourceId];
    if (!feats) return 0;
    var f = layer.countFilter;
    if (!f) return feats.length;
    return feats.filter(function(ft) {
        var raw = (ft.properties || {})[f.prop];
        var text = (raw === null || raw === undefined) ? '' : String(raw);
        if (f.contains !== undefined) return text.indexOf(f.contains) !== -1;
        if (f.notContains !== undefined) return text.indexOf(f.notContains) === -1;
        if (f.notVal !== undefined) return raw !== f.notVal;
        if (f.notIn !== undefined) return f.notIn.indexOf(raw) === -1;
        return raw === f.val;
    }).length;
}

// ── Build layer panel (header + body) from MAP_CONFIG.layers ──
(function buildLayerPanel() {
    var panel = document.getElementById('controls');
    var groupsSeen = {};

    // Panel header: title + show/hide-all
    var head = document.createElement('div');
    head.className = 'panel-head';
    var h3 = document.createElement('h3'); h3.textContent = 'Layers';
    var allBtn = document.createElement('button');
    allBtn.className = 'panel-toggle-all'; allBtn.type = 'button'; allBtn.textContent = 'Hide all';
    // On a phone (below 768 px) the panel would cover nearly all of the map, so it starts
    // closed: this button stands in the title's place and opens and closes it. The
    // stylesheet shows the button, and hides a closed panel's rows, only at that width.
    var openBtn = document.createElement('button');
    openBtn.className = 'panel-open'; openBtn.type = 'button';
    openBtn.setAttribute('aria-expanded', 'false');
    openBtn.setAttribute('aria-controls', 'layers-panel-body');
    openBtn.innerHTML = 'Layers <span class="section-chevron" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg></span>';
    panel.classList.add('panel-closed');
    openBtn.addEventListener('click', function() {
        var closed = panel.classList.toggle('panel-closed');
        openBtn.setAttribute('aria-expanded', String(!closed));
    });
    head.appendChild(h3); head.appendChild(openBtn); head.appendChild(allBtn);
    panel.appendChild(head);

    var body = document.createElement('div');
    body.className = 'panel-body'; body.id = 'layers-panel-body';
    panel.appendChild(body);

    allBtn.addEventListener('click', function() {
        var boxes = body.querySelectorAll('input[type="checkbox"]');
        var anyOn = Array.prototype.some.call(boxes, function(b) { return b.checked; });
        var target = !anyOn;
        boxes.forEach(function(b) { if (b.checked !== target) { b.checked = target; b.dispatchEvent(new Event('change')); } });
        allBtn.textContent = target ? 'Hide all' : 'Show all';
    });

    // Build one layer-toggle row
    function buildToggle(layer, layerIds) {
        var label = document.createElement('label');
        label.className = 'layer-toggle';

        var cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.checked = layer.visible !== false;
        cb.dataset.layers = layerIds.join(',');

        var swatch = document.createElement('span');
        var st = layer.swatch || 'dot';
        // A swatch reads the palette's token, never its hex, so it follows the base map the
        // layer is painted over (OH2O.tokenize, map-core.js).
        var tint = OH2O.tokenize(layer.swatchColor || '#888');
        var styled = OH2O.tokenize(layer.swatchStyle);
        if (st === 'line') {
            swatch.className = 'swatch-line';
            if (layer.swatchStyle) swatch.style.cssText = styled;
            else swatch.style.borderColor = tint;
        } else if (st === 'line-dash') {
            swatch.className = 'swatch-line swatch-line-dash';
            swatch.style.borderColor = tint;
        } else if (st === 'dot') {
            swatch.className = 'swatch-dot';
            swatch.style.background = tint;
        } else if (st === 'square') {
            swatch.className = 'swatch-square';
            if (layer.swatchStyle) swatch.style.cssText = styled;
            else swatch.style.background = tint;
        } else if (st === 'fill') {
            swatch.className = 'swatch-fill';
            if (layer.swatchStyle) swatch.style.cssText = styled;
            else swatch.style.background = tint;
        } else if (st === 'letter') {
            swatch.className = 'swatch-letter';
            swatch.textContent = layer.swatchText || 'A';
        } else if (st === 'triangle') {
            swatch.className = 'swatch-triangle';
            swatch.style.color = OH2O.tokenize(layer.swatchColor || '#ff6b4a');
            swatch.textContent = layer.swatchText || '▲';
        } else if (st === 'diamond') {
            swatch.className = 'swatch-diamond';
            swatch.style.color = OH2O.tokenize(layer.swatchColor || '#44aaff');
            swatch.textContent = layer.swatchText || '◆';
        } else if (st === 'custom') {
            // A mark in its own shape; the crop ET ramp is a fill, not a mark, and takes no casing.
            if (!/gradient/.test(layer.swatchStyle || '')) swatch.className = 'swatch-custom';
            if (layer.swatchStyle) swatch.style.cssText = styled;
        }

        var name = document.createElement('span');
        name.className = 'layer-name';
        name.textContent = layer.label || layer.id;

        label.appendChild(cb);
        label.appendChild(swatch);
        label.appendChild(name);

        // Feature-count badge (filled after geojson loads). Only for layers with a source.
        var srcId = layer.source || MAP_CONFIG.sourceId;
        if (srcId) {
            var count = document.createElement('span');
            count.className = 'layer-count';
            count.dataset.countSource = srcId;
            // The layer id is the handle back to the layer object, so the count
            // reads `layer.countFilter` directly instead of round-tripping the
            // filter through JSON in the DOM.
            count.dataset.layerId = layer.id;
            count.textContent = '·';
            label.appendChild(count);
        }
        return label;
    }

    var hasSections = MAP_CONFIG.layers.some(function(l) { return l.section; });

    if (!hasSections) {
        MAP_CONFIG.layers.forEach(function(layer) {
            if (layer.groupHidden || layer.panelHidden) return;
            var layerIds = [layer.id];
            if (layer.glow) layerIds.unshift(layer.id + '-glow');
            if (layer.label_id) layerIds.push(layer.label_id);
            if (layer.group) {
                if (groupsSeen[layer.group]) return;
                groupsSeen[layer.group] = true;
                layerIds = [];
                MAP_CONFIG.layers.forEach(function(l) {
                    if (l.group === layer.group) {
                        if (l.glow) layerIds.push(l.id + '-glow');
                        layerIds.push(l.id);
                        if (l.label_id) layerIds.push(l.label_id);
                    }
                });
            }
            body.appendChild(buildToggle(layer, layerIds));
        });
        return;
    }

    // Grouped mode
    var sectionOrder = [], sectionMap = {};
    MAP_CONFIG.layers.forEach(function(layer) {
        if (layer.groupHidden || layer.panelHidden) return;
        var sectionName = layer.section || 'Other';
        if (!sectionMap[sectionName]) { sectionMap[sectionName] = []; sectionOrder.push(sectionName); }
        if (layer.group) {
            if (groupsSeen[layer.group]) return;
            groupsSeen[layer.group] = true;
        }
        sectionMap[sectionName].push(layer);
    });

    sectionOrder.forEach(function(sectionName) {
        var layers = sectionMap[sectionName];
        var section = document.createElement('div');
        section.className = 'layer-section';
        var header = document.createElement('div');
        header.className = 'layer-section-header';
        header.innerHTML = '<span class="section-chevron" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg></span> ' + sectionName;
        header.addEventListener('click', function() { section.classList.toggle('collapsed'); });
        section.appendChild(header);

        layers.forEach(function(layer) {
            var layerIds = [layer.id];
            if (layer.glow) layerIds.unshift(layer.id + '-glow');
            if (layer.label_id) layerIds.push(layer.label_id);
            if (layer.group) {
                layerIds = [];
                MAP_CONFIG.layers.forEach(function(l) {
                    if (l.group === layer.group) {
                        if (l.glow) layerIds.push(l.id + '-glow');
                        layerIds.push(l.id);
                        if (l.label_id) layerIds.push(l.label_id);
                    }
                });
            }
            section.appendChild(buildToggle(layer, layerIds));
        });
        body.appendChild(section);
    });
})();

// ── The panel says when it scrolls ──
// At 1,730 x 1,000 the panel fit with MONITORING visible; at 1,440 x 900 it
// clipped the last section with nothing on screen to say so. `#controls::after`
// (map-engine.css) draws a bottom fade in the card colour; this toggles the
// `.panel-can-scroll` class that shows it while more of the body lies below
// the visible part, and removes it once the reader has scrolled to the end. Runs on
// scroll, on section collapse/expand (both change `.panel-body.scrollHeight`
// without a scroll event of their own) and on viewport resize.
(function panelScrollFade() {
    var panel = document.getElementById('controls');
    var body = panel ? panel.querySelector('.panel-body') : null;
    if (!panel || !body) return;

    function update() {
        var canScrollMore = body.scrollTop + body.clientHeight < body.scrollHeight - 2;
        panel.classList.toggle('panel-can-scroll', canScrollMore);
    }

    body.addEventListener('scroll', update);
    panel.addEventListener('click', function(e) {
        if (e.target.closest && e.target.closest('.layer-section-header, .panel-open')) {
            // The toggles above run synchronously in their own
            // listener; wait a frame so scrollHeight reflects the new layout.
            requestAnimationFrame(update);
        }
    });
    window.addEventListener('resize', update);
    update();
    requestAnimationFrame(update);
})();

// ── Legend ──
// The one swatch builder the legend uses.
function buildSwatch(swatchType, color, swatchStyle) {
    var sw = document.createElement('span');
    var st = swatchType || 'dot';
    color = OH2O.tokenize(color); swatchStyle = OH2O.tokenize(swatchStyle);
    if (st === 'dot') { sw.className = 'swatch-dot'; sw.style.background = color; }
    else if (st === 'square' || st === 'fill') { sw.className = 'swatch-fill'; if (swatchStyle) sw.style.cssText = swatchStyle; else sw.style.background = color; }
    else if (st === 'line') { sw.className = 'swatch-line'; sw.style.borderColor = color; }
    else if (st === 'line-dash') { sw.className = 'swatch-line swatch-line-dash'; sw.style.borderColor = color; }
    return sw;
}

// The legend carries ONLY what the Layers panel structurally cannot show.
//
// Today that is exactly one thing: the per-zone-name colour breakdown, where a
// single layer is painted in many named colours. The panel can give that layer
// one row and one swatch; it cannot name the five greens inside it.
//
// It deliberately does NOT list one row per layer. An earlier version
// did, and the result was a second panel saying what the first already said —
// same section headings, same names, same swatches, minus the feature counts.
// The Layers panel is the map's
// key: it names every layer, shows its colour, AND says how many of each there
// are, and it is always on screen. The defect actually reported was a
// legend naming "Drinking Water Facilities" over a layer with zero features
// while 206 unlabelled red dots went unnamed. That is fixed by DELETING that
// hardcoded row, not by adding eleven more beside it.
//
// So this runs at script-load and depends on no fetched data: with no per-layer
// count gating anything, making it wait on the GeoJSON would imply a dependency
// that does not exist.
function buildLegend() {
    var legendEl = document.getElementById('legend');
    if (!legendEl) return;

    var sections = (MAP_CONFIG.legend || []).filter(function(section) {
        return section.items && section.items.length;
    });

    // An instance with no management-area zones shows an ABSENT legend, not an
    // empty box — every layer is still keyed by the Layers panel.
    if (!sections.length) { legendEl.style.display = 'none'; return; }

    sections.forEach(function(section, i) {
        var h4 = document.createElement('h4');
        if (i > 0) h4.style.marginTop = '12px';
        h4.textContent = section.title;
        legendEl.appendChild(h4);
        section.items.forEach(function(item) {
            var row = document.createElement('div');
            row.className = 'legend-row';
            row.appendChild(buildSwatch(item.swatch, item.color, item.swatchStyle));
            row.appendChild(document.createTextNode(item.label));
            legendEl.appendChild(row);
        });
    });
}
buildLegend();

var currentBase = MAP_CONFIG.basemap || 'aerial';

var map = new maplibregl.Map({
    cooperativeGestures: true,  // plain scroll passes to the page; Cmd/Ctrl+scroll zooms
    container: 'map',
    style: OH2O.basemapStyle(currentBase),
    center: MAP_CONFIG.center,
    zoom: MAP_CONFIG.zoom,
    maxZoom: MAP_CONFIG.maxZoom || 18,
    attributionControl: true
});

// The space kept free around the area. A wide window leaves room for the open Layers panel.
// On a phone the panel starts closed, and that room is more than the map has: MapLibre
// would refuse the fit and stay zoomed out.
function framePadding(fallback) {
    var phone = MAP_CONFIG.fitBoundsPaddingPhone && window.matchMedia('(max-width: 767px)').matches;
    return (phone ? MAP_CONFIG.fitBoundsPaddingPhone : MAP_CONFIG.fitBoundsPadding) || fallback;
}

if (MAP_CONFIG.fitBounds) {
    map.fitBounds(MAP_CONFIG.fitBounds, { padding: framePadding(40), duration: 0 });
}
// The base map follows the page's theme while the map is open (map-core.js watches it).
if (OH2O.switchBasemap) OH2O.switchBasemap(map, currentBase);

// Zoom/compass live TOP-LEFT with the rest of the map controls (basemap, tools,
// coords) so the entire RIGHT edge belongs to the LAYERS panel and the two can
// never collide. CSS (.maplibregl-ctrl-top-left) drops this group below #coords.
map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'top-left');
// The scale is a ruler in the bottom-right corner, above the credit (map-engine.css).
map.addControl(new maplibregl.ScaleControl({ maxWidth: 120, unit: 'imperial' }), 'bottom-right');

// ── Basemap switching (delegates to the shared toolkit) ──
window.switchBase = function(mode) {
    currentBase = OH2O.switchBasemap(map, mode);
    document.querySelectorAll('#toolbar .tb-group:first-child .tb-btn').forEach(function(b) { b.classList.remove('active'); });
    var btn = document.getElementById(currentBase === 'map' ? 'btn-map' : 'btn-aerial');
    if (btn) btn.classList.add('active');
};

// Reset returns to the frame the page opened on: the area fitted into the space
// framePadding leaves, not a centre and a zoom that ignore the panel.
window.resetView = function() {
    if (MAP_CONFIG.fitBounds) {
        map.fitBounds(MAP_CONFIG.fitBounds, { padding: framePadding(60), maxZoom: 14, pitch: 0, bearing: 0, duration: 1200 });
        return;
    }
    map.flyTo({ center: MAP_CONFIG.center, zoom: MAP_CONFIG.zoom, pitch: 0, bearing: 0, duration: 1200 });
};
window.planimetricView = function() { map.easeTo({ pitch: 0, bearing: 0, duration: 800 }); };

// ── Measure tool ──
var _measureActive = false, _mPts = [], _mMarkers = [], _mPopup = null;
window.toggleMeasure = function() {
    _measureActive = !_measureActive;
    document.getElementById('btn-measure').classList.toggle('active', _measureActive);
    map.getCanvas().style.cursor = _measureActive ? 'crosshair' : '';
    if (!_measureActive) clearMeasure();
};
function clearMeasure() {
    _mMarkers.forEach(function(m) { m.remove(); });
    _mMarkers = []; _mPts = [];
    if (map.getSource('measure-line')) {
        try { map.removeLayer('measure-line-layer'); } catch(e) {}
        try { map.removeSource('measure-line'); } catch(e) {}
    }
    if (_mPopup) { _mPopup.remove(); _mPopup = null; }
}
function haversine(a, b) {
    var R = 6371000, toR = function(d) { return d * Math.PI / 180; };
    var dLat = toR(b[1]-a[1]), dLon = toR(b[0]-a[0]);
    var s = Math.sin(dLat/2)*Math.sin(dLat/2) + Math.cos(toR(a[1]))*Math.cos(toR(b[1]))*Math.sin(dLon/2)*Math.sin(dLon/2);
    return R * 2 * Math.atan2(Math.sqrt(s), Math.sqrt(1-s));
}
function fmtDist(m) {
    var km = m/1000, mi = km*0.621371;
    return km < 1 ? m.toFixed(0)+' m' : km.toFixed(2)+' km ('+mi.toFixed(2)+' mi)';
}
// The measuring line is a tool, not a record: the selection colour, never gold
// (gold is a well). No literal fallback: geography/map.html loads map-core.js
// before this file in the same map_scripts block, so the palette is always there.
var MEASURE = OH2O.colors.selection;
map.on('click', function(e) {
    if (!_measureActive) return;
    var pt = [e.lngLat.lng, e.lngLat.lat];
    _mPts.push(pt);
    var el = document.createElement('div');
    el.style.cssText = 'width:10px;height:10px;background:' + OH2O.tokenize(MEASURE) + ';border:2px solid ' + OH2O.tokenize(OH2O.colors.frameCasing) + ';border-radius:50%;';
    _mMarkers.push(new maplibregl.Marker({ element: el }).setLngLat(pt).addTo(map));
    if (_mPts.length > 1) {
        var gj = { type:'Feature', geometry:{ type:'LineString', coordinates:_mPts } };
        if (map.getSource('measure-line')) { map.getSource('measure-line').setData(gj); }
        else {
            map.addSource('measure-line', { type:'geojson', data:gj });
            map.addLayer({ id:'measure-line-layer', type:'line', source:'measure-line',
                paint:{'line-color': MEASURE,'line-width':2.5,'line-dasharray':[4,3]} });
        }
        var total = 0;
        for (var i=1; i<_mPts.length; i++) total += haversine(_mPts[i-1], _mPts[i]);
        if (_mPopup) _mPopup.remove();
        _mPopup = new maplibregl.Popup({ closeButton:false, closeOnClick:false, className:'measure-popup', anchor:'bottom' })
            .setLngLat(pt).setHTML('<strong>'+fmtDist(total)+'</strong>').addTo(map);
    }
});
map.on('dblclick', function(e) { if (_measureActive) { e.preventDefault(); window.toggleMeasure(); } });
document.addEventListener('keydown', function(e) { if (e.key === 'Escape' && _measureActive) window.toggleMeasure(); });

// ── Fetch GeoJSON sources and load data layers ──
map.on('load', function() {
    var fetches = (MAP_CONFIG.geojsonSources || []).map(function(src) {
        return fetch(src.url)
            .then(function(r) { return r.json(); })
            .then(function(data) { return { id: src.id, data: data }; })
            .catch(function(err) {
                console.warn('Failed to fetch GeoJSON source "' + src.id + '":', err);
                return { id: src.id, data: { type: 'FeatureCollection', features: [] } };
            });
    });

    Promise.all(fetches).then(function(results) {
        // The record marks are images (OH2O.marks); register them before any layer names one.
        if (OH2O.registerMarks) OH2O.registerMarks(map);
        var sourceCounts = {};
        results.forEach(function(result) {
            map.addSource(result.id, { type: 'geojson', data: result.data });
            sourceCounts[result.id] = (result.data && result.data.features) ? result.data.features : [];
        });

        if (MAP_CONFIG.inlineSources) {
            Object.keys(MAP_CONFIG.inlineSources).forEach(function(srcId) {
                map.addSource(srcId, MAP_CONFIG.inlineSources[srcId]);
            });
        }

        MAP_CONFIG.layers.forEach(function(layer) {
            var sourceId = layer.source || MAP_CONFIG.sourceId;

            if (layer.glow) {
                var glowDef = { id: layer.id + '-glow', type: layer.type, source: sourceId, paint: {} };
                if (layer.filter) glowDef.filter = layer.filter;
                if (layer.minzoom) glowDef.minzoom = layer.minzoom;
                if (layer.type === 'line') {
                    glowDef.paint = { 'line-color': layer.paint['line-color'] || '#fff',
                        'line-width': layer.glow.width || 10, 'line-opacity': layer.glow.opacity || 0.12, 'line-blur': layer.glow.blur || 6 };
                } else if (layer.type === 'circle') {
                    glowDef.paint = layer.glow.paint || { 'circle-radius': layer.glow.width || 14,
                        'circle-color': layer.paint['circle-color'] || '#fff', 'circle-opacity': layer.glow.opacity || 0.15, 'circle-blur': layer.glow.blur || 1 };
                }
                if (layer.visible === false) glowDef.layout = { visibility: 'none' };
                map.addLayer(glowDef);
            }

            var layerDef = { id: layer.id, type: layer.type, source: sourceId, paint: layer.paint || {} };
            if (layer.layout) layerDef.layout = Object.assign({}, layer.layout);
            if (layer.filter) layerDef.filter = layer.filter;
            if (layer.minzoom) layerDef.minzoom = layer.minzoom;
            if (layer.maxzoom) layerDef.maxzoom = layer.maxzoom;
            if (layer.visible === false || layer.groupHidden) {
                layerDef.layout = layerDef.layout || {};
                layerDef.layout.visibility = 'none';
            }
            map.addLayer(layerDef);
        });

        // Populate feature-count badges
        var layersById = {};
        MAP_CONFIG.layers.forEach(function(l) { layersById[l.id] = l; });
        document.querySelectorAll('.layer-count').forEach(function(badge) {
            var layer = layersById[badge.dataset.layerId];
            // A source that was never fetched (an inline source, say) has no
            // feature array to count, and blank is more honest there than 0.
            if (!layer || !sourceCounts[badge.dataset.countSource]) { badge.textContent = ''; return; }
            var n = countFeatures(layer, sourceCounts);
            badge.textContent = n.toLocaleString('en-US');
            // A row that keys a kind of record the site has none of (a zone type no zone has) leaves the panel.
            if (layer.hideWhenEmpty && n === 0) { var row = badge.closest('.layer-toggle'); if (row) row.style.display = 'none'; }
        });

        // ── Popups (single instance) ──
        var _activePopup = null;
        Object.keys(MAP_CONFIG.popups || {}).forEach(function(layerId) {
            map.on('click', layerId, function(e) {
                if (_measureActive) return;
                if (_activePopup) _activePopup.remove();
                var props = e.features[0].properties;
                var coords = e.features[0].geometry.type === 'Point'
                    ? e.features[0].geometry.coordinates.slice() : [e.lngLat.lng, e.lngLat.lat];
                _activePopup = new maplibregl.Popup({ maxWidth: '280px' })
                    .setLngLat(coords).setHTML(MAP_CONFIG.popups[layerId](props, coords)).addTo(map);
                // A picked well's or point of diversion's popup moves beside its use areas (map-core.js).
                if (OH2O.placePopup) OH2O.placePopup(map, _activePopup, layerId, props, coords);
            });
            map.on('mouseenter', layerId, function() { if (!_measureActive) map.getCanvas().style.cursor = 'pointer'; });
            map.on('mouseleave', layerId, function() { if (!_measureActive) map.getCanvas().style.cursor = ''; });
        });

        // ── Fit bounds ──
        if (MAP_CONFIG.fitBounds) {
            map.fitBounds(MAP_CONFIG.fitBounds, { padding: framePadding(60), maxZoom: 14, duration: 1000 });
        } else if (MAP_CONFIG.fitToData) {
            var bounds = null;
            results.forEach(function(result) {
                if (!result.data || !result.data.features) return;
                result.data.features.forEach(function(f) {
                    if (!f.geometry || !f.geometry.coordinates) return;
                    flattenCoords(f.geometry).forEach(function(c) {
                        if (!bounds) bounds = new maplibregl.LngLatBounds(c, c); else bounds.extend(c);
                    });
                });
            });
            if (bounds) map.fitBounds(bounds, { padding: 60, maxZoom: 14, duration: 1000 });
        }
    });
});

function flattenCoords(geometry) {
    var type = geometry.type, coords = geometry.coordinates, result = [];
    if (type === 'Point') result.push(coords);
    else if (type === 'MultiPoint' || type === 'LineString') result = coords;
    else if (type === 'MultiLineString' || type === 'Polygon') coords.forEach(function(ring) { result = result.concat(ring); });
    else if (type === 'MultiPolygon') coords.forEach(function(poly) { poly.forEach(function(ring) { result = result.concat(ring); }); });
    return result;
}

// ── Coordinate display ──
var coordText = document.getElementById('coord-text');
var coordLink = document.getElementById('coord-link');
function updateCoords() {
    var c = map.getCenter();
    var lat = c.lat.toFixed(4), lng = c.lng.toFixed(4);
    if (coordText) coordText.textContent = lat + ', ' + lng;
    if (coordLink) coordLink.href = 'https://www.google.com/maps/@' + lat + ',' + lng + ',14z';
}
window.copyCoords = function() {
    var text = coordText.textContent;
    try { navigator.clipboard.writeText(text); } catch(e) {
        var ta = document.createElement('textarea');
        ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
        document.body.appendChild(ta); ta.select(); document.execCommand('copy'); document.body.removeChild(ta);
    }
    var toast = document.getElementById('coord-toast');
    toast.textContent = '✓ Copied to clipboard';
    toast.classList.add('copied'); toast.style.opacity = '1';
    setTimeout(function() { toast.classList.remove('copied'); }, 250);
    setTimeout(function() { toast.style.opacity = '0'; }, 1500);
};
map.on('move', updateCoords);
updateCoords();

// ── Layer toggle checkboxes ──
document.querySelectorAll('#controls input[type="checkbox"]').forEach(function(cb) {
    cb.addEventListener('change', function() {
        var vis = this.checked ? 'visible' : 'none';
        this.dataset.layers.split(',').forEach(function(id) {
            if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', vis);
        });
    });
});

window._mapEngine = { map: map };

})();
