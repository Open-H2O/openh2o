/* map-core.js — OpenH2O shared cartographic toolkit (single source of truth)
   Loaded on every page that renders a MapLibre map, BEFORE map-engine.js or any
   inline detail-map script. Extends window.OH2O with:
     - colors            entity color palette
     - entities          per-entity symbology + zoom-dependent label specs
     - basemapStyle()    combined dark-vector + light-vector + aerial-raster MapLibre style
     - switchBasemap()   toggle Map <-> Aerial without rebuilding the map; Map follows the theme
     - addMarkLayer/addAreaLayers/makeLabelLayer  one kind of record drawn the same on every map
     - popupHtml        one popup style for every map
   The dark basemap is a recolored OpenFreeMap (OpenMapTiles schema) vector style and
   the light one is OpenFreeMap's Positron in the light theme's paper colours, both
   keyless and unlimited, fonts+sprites served by OpenFreeMap. Aerial is Esri.

   STREAMING BASEMAPS (operator note): the platform does NOT self-host a custom
   basemap style or tile server. Both basemaps STREAM their tiles live from
   external services every time a map loads:
     - Aerial (default): Esri World Imagery + reference labels from
       server.arcgisonline.com (see OH2O._AERIAL_SOURCES below).
     - Map (dark and light): OpenFreeMap vector tiles (tiles.openfreemap.org/planet) +
       a Natural Earth raster underlay, plus OpenFreeMap fonts/sprites (OH2O.GLYPHS /
       OH2O.SPRITE / OH2O._DARK_SOURCES below). The two styles read the one source.
   Implication: the map's backdrop depends on those third-party services staying
   reachable. If Esri or OpenFreeMap is down or blocked, basemap tiles fail to
   load (the app's own GeoJSON layers still render). No tile-server install is
   part of deployment; there is nothing local to provision or back up for maps. */
(function () {
'use strict';
var OH2O = window.OH2O = window.OH2O || {};

/* ── Entity color palette ─────────────────────────────────────────────── */
OH2O.colors = {
    // Water is one blue: rivers by stream order, canals thinner and greyer.
    river: '#4FA3E0', canal: '#6F9FC4',
    // OpenET's field outlines: a dashed line in the primary text colour, so it reads over the
    // aerial and the dark basemap and never as one of the site's own entities.
    openet: '#E7EEF2',
    // The palette by role (tokens.css names each one). Every map reads these.
    frame: '#E7EEF2', frameCasing: '#0B121B', managementArea: '#D8C7A6', serviceArea: '#46B3C4',
    useArea: '#1B7FAF', useAreaLine: '#3DB4E0',
    well: '#E0A446', pod: '#46B3C4', drinking: '#A9DCFF', recharge: '#9B87F5', station: '#C3CDD6',
    selection: '#F4F7F9', markRing: '#F4F7F9',
    cropEt1: '#F3E6B3', cropEt2: '#B9DCA0', cropEt3: '#6FC3B1', cropEt4: '#2F97C1', cropEt5: '#1B5AA6',
    noFigure: '#8FA3AE'
};
/* The same names on the light base map. The palette follows the background, not the theme: the aerial
   photo and the dark map take OH2O.colors in either theme, and only the light map takes these darker
   shades (each line and mark 3:1 and each label 4.5:1 on its ground, #EFECE4). A river or a canal is
   see-through on the other two grounds and solid here (OH2O.solidOnLight), so that what is painted
   reads 3:1 as well and a river stays blue beside the black boundary. Two roles that share a
   value above share one here as well, because a layer is repainted by looking its value up. The casing
   is the paper, selection (a picked use area's outline, the measuring line) is ink, and markRing, the
   ring inside every filled mark, stays white. tokens.css holds the same values under
   [data-map-base="light"] for every key to read; tests/test_map_palette_single_source.py keeps them equal. */
OH2O.colorsOnLight = {
    river: '#2F7FB8', canal: '#5C86A8',
    openet: '#161C21',
    frame: '#161C21', frameCasing: '#F6F4EF', managementArea: '#7A6234', serviceArea: '#0B6F66',
    useArea: '#1B7FAF', useAreaLine: '#165F8C',
    well: '#9A6A0C', pod: '#0B6F66', drinking: '#2F86C4', recharge: '#6E57D6', station: '#5F6B75',
    selection: '#161C21', markRing: '#FFFFFF',
    cropEt1: '#F3E6B3', cropEt2: '#B9DCA0', cropEt3: '#6FC3B1', cropEt4: '#2F97C1', cropEt5: '#1B5AA6',
    noFigure: '#6F828C'
};

/* ── PREVIEW, not approved: the valley symbology ──────────────────────────
   Shown only in a browser that opened a map with ?symbology=valley; ?symbology=current
   goes back. Kept in localStorage so every map in the site follows. A Central Valley
   aerial is crop green beside straw and tan uplands, so a mark or line in a gold or a
   sand disappears there. A well is a surveyor's glyph
   (OH2O._wellGlyph) in one of the two colorways below. A management area
   becomes a solid butter line over a dark casing: no dash to break up an outline traced
   from parcel corners, and the casing parts it from pale ground. Any other zone is a thin
   solid teal line. Removed, or made the default, on the maintainer's answer. */
OH2O.symbologyPreview = (function () {
    try {
        var q = new URLSearchParams(window.location.search).get('symbology');
        if (q === 'valley') window.localStorage.setItem('oh2o-symbology', 'valley');
        if (q === 'current') window.localStorage.removeItem('oh2o-symbology');
        return window.localStorage.getItem('oh2o-symbology') === 'valley';
    } catch (e) { return false; }
})();
/* Two colorways for the well glyph, picked with ?well=survey or ?well=hydro. Survey is white
   linework on the photo and the dark map and ink on the light map: the glyph's shape carries it.
   Hydro is the topographic map's water blue, as a survey map draws a water well. */
OH2O.PREVIEW_WELLS = {
    survey: { dark: '#F2EFE8', light: '#1F2A33' },
    hydro:  { dark: '#7CC4FF', light: '#1A5DAB' },
    // A spring green, cooler and lighter than any crop, so the plate and halo part it from a field.
    green:  { dark: '#5FE3A1', light: '#17784A' }
};
OH2O.previewWell = (function () {
    try {
        var q = new URLSearchParams(window.location.search).get('well');
        if (q && OH2O.PREVIEW_WELLS[q]) window.localStorage.setItem('oh2o-well', q);
        var v = window.localStorage.getItem('oh2o-well');
        return OH2O.PREVIEW_WELLS[v] ? v : 'green';
    } catch (e) { return 'green'; }
})();
OH2O.PREVIEW_VALUES = {
    // A point of diversion takes surface water, so it is the water blue.
    dark:  { managementArea: '#F2CF5B', well: OH2O.PREVIEW_WELLS[OH2O.previewWell].dark, pod: '#7CC4FF' },
    light: { managementArea: '#8A6100', well: OH2O.PREVIEW_WELLS[OH2O.previewWell].light, pod: '#1A5DAB' }
};
if (OH2O.symbologyPreview) {
    Object.assign(OH2O.colors, OH2O.PREVIEW_VALUES.dark);
    Object.assign(OH2O.colorsOnLight, OH2O.PREVIEW_VALUES.light);
    (function () {
        var css = function (v) {
            return '--color-entity-management-area:' + v.managementArea + ';--color-entity-well:' + v.well + ';--color-entity-pod:' + v.pod + ';';
        };
        var st = document.createElement('style');
        st.textContent = ':root{' + css(OH2O.PREVIEW_VALUES.dark) + '}[data-map-base="light"]{' + css(OH2O.PREVIEW_VALUES.light) + '}'
            + '.swatch-line-dash{border-top-style:solid}';
        (document.head || document.documentElement).appendChild(st);
    })();
}
/* The key's well swatch is the pumping glyph itself, drawn once per palette after the marks exist. */
OH2O.previewWellSwatch = function () {
    if (!OH2O.symbologyPreview || OH2O._wellSwatchDone) return;
    OH2O._wellSwatchDone = true;
    function url(kind, pal) {
        var px = OH2O._glyph(OH2O.marks[kind], pal), c = document.createElement('canvas');
        c.width = px.data.width; c.height = px.data.height; c.getContext('2d').putImageData(px.data, 0, 0);
        return 'url(' + c.toDataURL() + ')';
    }
    var kinds = ['well', 'pod', 'recharge', 'station', 'drinking'], dark = '', light = '', rules = '';
    var look = 'background-size:contain;background-repeat:no-repeat;background-position:center;background-color:transparent!important;border:0!important;border-radius:0!important;width:16px!important;height:16px!important;transform:none!important;margin:0!important;';
    kinds.forEach(function (k) {
        dark += '--glyph-' + k + ':' + url(k, OH2O.colors) + ';';
        light += '--glyph-' + k + ':' + url(k, OH2O.colorsOnLight) + ';';
        rules += '.swatch-mark-' + k + (k === 'station' ? ':not(.state-fresh):not(.state-stale)' : '') + '{background-image:var(--glyph-' + k + ')!important;' + look + '}';
    });
    var st = document.createElement('style');
    st.textContent = ':root{' + dark + '--well-glyph:var(--glyph-well)}[data-map-base="light"]{' + light + '--well-glyph:var(--glyph-well)}' + rules;
    document.head.appendChild(st);
};
/* The Layers panel's swatch for a kind of mark, in the preview. */
OH2O.glyphSwatchStyle = function (kind) {
    return 'display:inline-block;width:16px;height:16px;flex:none;background-image:var(--glyph-' + kind + ');background-size:contain;background-repeat:no-repeat;background-position:center';
};

/* ── The palette follows the background ──────────────────────────────────
   A map draws on one of three backgrounds: the aerial photo and the dark map take
   OH2O.colors (pale lines and labels), the light map takes OH2O.colorsOnLight. Every
   template writes its layers in OH2O.colors; this file alone turns them into the
   palette the map shows now.
     - addLayer and setPaintProperty on every map (wrapped once, on MapLibre's Map
       class) remember the paint as it was written, and paint a layer added while
       the light map shows in the light palette.
     - When the background changes (OH2O._applyBase, below), each remembered paint
       is translated from the original, never from what is on screen, so a run of
       Map, Aerial, Map, Aerial leaves nothing accumulated.
     - A color is translated by looking its OH2O.colors value up: one value, one
       role. markRing is left out of the lookup because only the mark images read it.
     - Mark images are drawn again with map.updateImage.
     - data-map-base ("light" or "dark") goes on the map's container, its parent and
       its card, so every swatch that reads a --color-entity-* token follows. */
OH2O.palette = function (name) { return name === 'light' ? OH2O.colorsOnLight : OH2O.colors; };
OH2O._roleByValue = {};
Object.keys(OH2O.colors).forEach(function (role) {
    var v = OH2O.colors[role].toLowerCase();
    if (role !== 'markRing' && !OH2O._roleByValue[v]) OH2O._roleByValue[v] = role;
});
/* A color, or any paint value or expression that holds colors, in the named palette. */
OH2O.toPalette = function (value, pal) {
    if (typeof value === 'string') {
        var role = OH2O._roleByValue[value.toLowerCase()];
        return role ? pal[role] : value;
    }
    if (Array.isArray(value)) return value.map(function (v) { return OH2O.toPalette(v, pal); });
    if (value && typeof value === 'object') {
        var out = {};
        Object.keys(value).forEach(function (k) { out[k] = OH2O.toPalette(value[k], pal); });
        return out;
    }
    return value;
};
/* A style string or color for a swatch in a key, with each palette color replaced by its
   --color-entity-* token, so a key reads the value its mark is drawn in. */
OH2O.tokenize = function (text) {
    if (typeof text !== 'string') return text;
    return text.replace(/#[0-9a-fA-F]{6}\b/g, function (hex) {
        var role = OH2O._roleByValue[hex.toLowerCase()];
        return role ? 'var(--color-entity-' + role.replace(/([A-Z])/g, '-$1').replace(/(\d+)$/, '-$1').toLowerCase() + ')' : hex;
    });
};
/* A layer's paint in the named palette. Waterways lose their transparency on the light map: thinned
   by the paper under them, neither blue would read. */
OH2O.solidOnLight = ['river', 'canal'];
OH2O.paintIn = function (paint, name) {
    var out = OH2O.toPalette(OH2O._clone(paint) || {}, OH2O.palette(name)), color = (paint || {})['line-color'];
    if (typeof color === 'string' && OH2O.solidOnLight.indexOf(OH2O._roleByValue[color.toLowerCase()]) >= 0) {
        out['line-opacity'] = name === 'light' ? 1 : out['line-opacity'];
    }
    return out;
};
OH2O._clone = function (v) { return v === undefined ? v : JSON.parse(JSON.stringify(v)); };

/* Wrap addLayer, setPaintProperty and removeLayer once. Needs MapLibre; called wherever a
   style is built, which is before any map is. */
OH2O._patchMapClass = function () {
    var M = window.maplibregl && window.maplibregl.Map && window.maplibregl.Map.prototype;
    if (!M || M.__oh2oPatched) return;
    M.__oh2oPatched = true;
    var add = M.addLayer, setPaint = M.setPaintProperty, remove = M.removeLayer;
    M.__oh2oSetPaint = setPaint;
    M.addLayer = function (def) {
        var rest = Array.prototype.slice.call(arguments, 1);
        if (def && def.id && def.type !== 'raster') {
            (this.__oh2oOrig = this.__oh2oOrig || {})[def.id] = OH2O._clone(def.paint) || {};
            if (this.__oh2oPalette === 'light') {
                def = Object.assign({}, def, { paint: OH2O.paintIn(def.paint, 'light') });
            }
        }
        return add.apply(this, [def].concat(rest));
    };
    M.setPaintProperty = function (id, name, value) {
        var rest = Array.prototype.slice.call(arguments, 3);
        if (this.__oh2oOrig && this.__oh2oOrig[id]) {
            this.__oh2oOrig[id][name] = OH2O._clone(value);
            if (this.__oh2oPalette === 'light') value = OH2O.toPalette(value, OH2O.colorsOnLight);
        }
        return setPaint.apply(this, [id, name, value].concat(rest));
    };
    M.removeLayer = function (id) {
        if (this.__oh2oOrig) delete this.__oh2oOrig[id];
        return remove.apply(this, arguments);
    };
};
OH2O._patchMapClass();

/* Run fn(paletteName) after a map's background, or the theme under it, changes. */
OH2O.onBase = function (map, fn) { (map.__oh2oFns = map.__oh2oFns || []).push(fn); };

/* Paint every remembered layer and mark in the named palette ('dark' or 'light'). */
OH2O._repaint = function (map, name) {
    var pal = OH2O.palette(name), orig = map.__oh2oOrig || {};
    var raw = window.maplibregl.Map.prototype.__oh2oSetPaint;
    map.__oh2oPalette = name;
    Object.keys(orig).forEach(function (id) {
        if (!map.getLayer(id)) { delete orig[id]; return; }
        var paint = OH2O.paintIn(orig[id], name);
        Object.keys(paint).forEach(function (prop) { raw.call(map, id, prop, paint[prop]); });
    });
    var images = map.__oh2oImages || {};
    Object.keys(images).forEach(function (image) {
        if (map.hasImage(image)) map.updateImage(image, OH2O._markPixels(images[image], pal).data);
    });
};
OH2O._setBaseAttr = function (map, name) {
    var host = map.getContainer();
    [host, host.parentElement, host.closest('.card-raised')].forEach(function (el) {
        if (el) el.setAttribute('data-map-base', name);
    });
};

/* ── Marks: one shape per kind of record ──────────────────────────────────
   Each kind of point record has its own hue AND its own shape, so a mark reads
   on the aerial, on the dark map and to a reader who cannot tell the hues apart:
   a well is a gold circle (as USGS draws a well), a point of diversion a teal
   square, a monitoring station a grey triangle, a recharge site a purple diamond,
   a drinking-water facility a light-blue ring (it shares a place with its well,
   so the ring sits around the well's circle). Every filled mark carries a light
   ring over a dark casing. Drawn once onto a canvas at twice the size and
   registered as the map image `mark-<kind>`. */
OH2O.marks = {
    well:     { shape: 'circle',   color: OH2O.colors.well,     size: 13 },
    pod:      { shape: 'square',   color: OH2O.colors.pod,      size: 13 },
    station:  { shape: 'triangle', color: OH2O.colors.station,  size: 14 },
    recharge: { shape: 'diamond',  color: OH2O.colors.recharge, size: 15 },
    drinking: { shape: 'ring',     color: OH2O.colors.drinking, size: 21 }
};
/* A mark's pixels, drawn in a palette: the casing, the ring and the kind's own color. */
/* PREVIEW, with the valley symbology: a well is drawn as a surveyor draws one, a circle on a
   crosshair. The circle's center says what the well does: filled, it pumps (production and
   agricultural wells); open, it is watched (monitoring and observation wells); a well that
   puts water back has its crosshair turned to an X (injection). Linework 1.5 px over a halo,
   and a plate of the halo's color inside the circle, so the glyph reads on crop, dry ground,
   roofs and the plain maps alike. */
OH2O._wellGlyph = function (m, pal) { return OH2O._glyph(m, pal); };
/* PREVIEW: every point record in the same hand as the well. 1.5 px linework over a halo, and a
   plate of the halo's color under each closed shape, so a symbol reads on any ground.
     pump, watch, inject  a well: a circle on a crosshair (see above)
     pod                  a point of diversion: a headgate, a square with the flow line through it
                          and the gate filled at its center
     recharge             a recharge site: a diamond with an arrow down into the ground
     station              a monitoring station: the surveyor's triangle with its center dot
     drinking             a drinking-water facility: a hexagon, open, drawn around the well it
                          shares a place with */
OH2O._glyph = function (m, pal) {
    var R = 2, lw = 1.5 * R, halo = 2.6 * R, k = m.kind;
    var extent = { pump: 8.5, watch: 8.5, inject: 8.5, pod: 8.5, recharge: 6.5, station: 7, drinking: 11 }[k] * R;
    var W = Math.ceil(2 * (extent + halo));
    var c = document.createElement('canvas'); c.width = W; c.height = W;
    var g = c.getContext('2d'), cx = W / 2;
    var color = OH2O.toPalette(m.color, pal), casing = pal.frameCasing;
    g.lineCap = 'round'; g.lineJoin = 'round';
    var ring = 5 * R, reach = 8.5 * R;
    function outline() {            // the closed shape
        g.beginPath();
        if (k === 'pod') { var h = 4.6 * R; g.rect(cx - h, cx - h, 2 * h, 2 * h); }
        else if (k === 'recharge') { var d = 6.5 * R; g.moveTo(cx, cx - d); g.lineTo(cx + d, cx); g.lineTo(cx, cx + d); g.lineTo(cx - d, cx); g.closePath(); }
        else if (k === 'station') { var t = 7 * R; g.moveTo(cx, cx - t); g.lineTo(cx + t * 0.92, cx + t * 0.6); g.lineTo(cx - t * 0.92, cx + t * 0.6); g.closePath(); }
        else if (k === 'drinking') { var r6 = 10.5 * R; for (var i = 0; i < 6; i++) { var a = Math.PI / 6 + i * Math.PI / 3; g[i ? 'lineTo' : 'moveTo'](cx + r6 * Math.cos(a), cx + r6 * Math.sin(a)); } g.closePath(); }
        else g.arc(cx, cx, ring, 0, Math.PI * 2);
    }
    function lines(full) {          // the open strokes
        g.beginPath();
        if (k === 'inject') {
            var dd = reach / Math.SQRT2;
            g.moveTo(cx - dd, cx - dd); g.lineTo(cx + dd, cx + dd); g.moveTo(cx + dd, cx - dd); g.lineTo(cx - dd, cx + dd);
        } else if (k === 'watch' || (k === 'pump' && full)) {
            g.moveTo(cx, cx - reach); g.lineTo(cx, cx + reach); g.moveTo(cx - reach, cx); g.lineTo(cx + reach, cx);
        } else if (k === 'pump') {
            g.moveTo(cx, cx - reach); g.lineTo(cx, cx - ring); g.moveTo(cx, cx + ring); g.lineTo(cx, cx + reach);
            g.moveTo(cx - reach, cx); g.lineTo(cx - ring, cx); g.moveTo(cx + ring, cx); g.lineTo(cx + reach, cx);
        } else if (k === 'pod') {
            var e = 4.6 * R;
            g.moveTo(cx - reach, cx); g.lineTo(cx - e, cx); g.moveTo(cx + e, cx); g.lineTo(cx + reach, cx);
        } else if (k === 'recharge') {
            g.moveTo(cx, cx - 3 * R); g.lineTo(cx, cx + 2.6 * R);
            g.moveTo(cx - 2.2 * R, cx + 0.4 * R); g.lineTo(cx, cx + 2.6 * R); g.lineTo(cx + 2.2 * R, cx + 0.4 * R);
        }
    }
    function core(fill) {           // the filled center
        g.beginPath();
        if (k === 'pump') g.arc(cx, cx, ring * 0.5, 0, Math.PI * 2);
        else if (k === 'pod') g.rect(cx - 1.4 * R, cx - 2.6 * R, 2.8 * R, 5.2 * R);
        else if (k === 'station') g.arc(cx, cx + 0.6 * R, 1.7 * R, 0, Math.PI * 2);
        else return;
        g.fillStyle = fill; g.fill();
    }
    // The halo, then the plate (not for the hexagon, which sits around a well).
    g.strokeStyle = casing; g.lineWidth = lw + halo;
    lines(true); g.stroke(); outline(); g.stroke();
    if (k !== 'drinking') { g.globalAlpha = 0.6; g.fillStyle = casing; outline(); g.fill(); g.globalAlpha = 1; }
    // The linework.
    g.strokeStyle = color; g.lineWidth = k === 'drinking' ? 1.8 * R : lw;
    lines(false); g.stroke(); outline(); g.stroke(); core(color);
    return { data: g.getImageData(0, 0, W, W), pixelRatio: R };
};
OH2O._markPixels = function (m, pal) {
    if (m.shape === 'glyph' || m.shape === 'well') return OH2O._glyph(m, pal);
    var R = 2, s = m.size * R, pad = 3 * R, W = s + pad * 2;
    var c = document.createElement('canvas'); c.width = W; c.height = W;
    var g = c.getContext('2d'), cx = W / 2, r = s / 2;
    var color = OH2O.toPalette(m.color, pal);
    g.beginPath();
    if (m.shape === 'circle' || m.shape === 'ring') g.arc(cx, cx, r, 0, Math.PI * 2);
    else if (m.shape === 'square') g.rect(cx - r * 0.86, cx - r * 0.86, r * 1.72, r * 1.72);
    else if (m.shape === 'diamond') { g.moveTo(cx, cx - r); g.lineTo(cx + r, cx); g.lineTo(cx, cx + r); g.lineTo(cx - r, cx); g.closePath(); }
    else if (m.shape === 'triangle') { g.moveTo(cx, cx - r); g.lineTo(cx + r * 0.95, cx + r * 0.75); g.lineTo(cx - r * 0.95, cx + r * 0.75); g.closePath(); }
    g.lineJoin = 'round';
    if (m.shape === 'ring') {
        g.lineWidth = 6 * R; g.strokeStyle = pal.frameCasing; g.stroke();
        g.lineWidth = 3 * R; g.strokeStyle = color; g.stroke();
    } else {
        g.lineWidth = 4.5 * R; g.strokeStyle = pal.frameCasing; g.stroke();
        g.lineWidth = 2 * R; g.strokeStyle = pal.markRing; g.stroke();
        g.fillStyle = color; g.fill();
    }
    return { data: g.getImageData(0, 0, W, W), pixelRatio: R };
};
/* Draw one mark onto a canvas and register it as the map image `name`, in the palette the
   map shows now. The spec is kept so the image is drawn again when the background changes. */
OH2O.drawMark = function (map, name, m) {
    if (map.hasImage(name)) return;
    var px = OH2O._markPixels(m, OH2O.palette(map.__oh2oPalette));
    map.addImage(name, px.data, { pixelRatio: px.pixelRatio });
    (map.__oh2oImages = map.__oh2oImages || {})[name] = m;
};
/* Give a registered image a new color (the freshness marks follow the theme). */
OH2O.recolorMark = function (map, name, color) {
    var spec = map.__oh2oImages && map.__oh2oImages[name];
    if (!spec) return;
    spec.color = color;
    if (map.hasImage(name)) map.updateImage(name, OH2O._markPixels(spec, OH2O.palette(map.__oh2oPalette)).data);
};
OH2O.registerMarks = function (map) {
    OH2O.previewWellSwatch();
    Object.keys(OH2O.marks).forEach(function (k) { OH2O.drawMark(map, 'mark-' + k, OH2O.marks[k]); });
};
/* A symbol layer's layout for one kind of mark: always drawn, sized by zoom. */
OH2O.markLayout = function (k, over) {
    var image = 'mark-' + k;
    if (OH2O.symbologyPreview && k === 'well') {
        image = ['match', ['coalesce', ['get', 'well_type_name'], ''],
                 ['Monitoring', 'Observation'], 'mark-well-watch', 'Injection', 'mark-well-inject', 'mark-well'];
    }
    return Object.assign({
        'icon-image': image, 'icon-allow-overlap': true, 'icon-ignore-placement': false,
        'icon-size': ['interpolate', ['linear'], ['zoom'], 9, 0.75, 13, 1, 16, 1.25]
    }, over || {});
};
if (OH2O.symbologyPreview) {
    OH2O.marks.well = { shape: 'glyph', kind: 'pump', color: OH2O.colors.well, size: 13 };
    OH2O.marks['well-watch'] = { shape: 'glyph', kind: 'watch', color: OH2O.colors.well, size: 13 };
    OH2O.marks['well-inject'] = { shape: 'glyph', kind: 'inject', color: OH2O.colors.well, size: 13 };
    OH2O.marks.pod = { shape: 'glyph', kind: 'pod', color: OH2O.colors.pod, size: 13 };
    OH2O.marks.recharge = { shape: 'glyph', kind: 'recharge', color: OH2O.colors.recharge, size: 13 };
    OH2O.marks.station = { shape: 'glyph', kind: 'station', color: OH2O.colors.station, size: 13 };
    OH2O.marks.drinking = { shape: 'glyph', kind: 'drinking', color: OH2O.colors.drinking, size: 21 };
}

/* One kind of record's marks as a symbol layer, on any map: the overview maps
   above a list, a record's own detail map and the Map page draw a well, a point
   of diversion, a station, a recharge point and a drinking-water facility the
   same way. Registers the marks once per map. opts:
     size      a fixed icon-size (a detail map's one mark is sized for its band)
     colorBy   { prop, values: { value: colour }, other: colour }: the kind's
               shape in a colour per value of `prop` (a station's triangle by
               freshness on the Monitoring page)
     filter, beforeId, layout   as MapLibre takes them
   Returns the layer id. */
OH2O.addMarkLayer = function (map, id, source, kind, opts) {
    opts = opts || {};
    OH2O.registerMarks(map);
    var layout = OH2O.markLayout(kind);
    if (opts.colorBy) {
        var by = opts.colorBy, image = ['match', ['get', by.prop]];
        Object.keys(by.values).forEach(function (v) {
            OH2O.drawMark(map, 'mark-' + kind + '-' + v, Object.assign({}, OH2O.marks[kind], { color: by.values[v] }));
            image.push(v, 'mark-' + kind + '-' + v);
        });
        OH2O.drawMark(map, 'mark-' + kind + '-other', Object.assign({}, OH2O.marks[kind], { color: by.other }));
        image.push('mark-' + kind + '-other');
        layout['icon-image'] = image;
    }
    if (opts.size != null) layout['icon-size'] = opts.size;
    Object.assign(layout, opts.layout || {});
    var def = { id: id, type: 'symbol', source: source, layout: layout };
    if (opts.filter) def.filter = opts.filter;
    map.addLayer(def, opts.beforeId);
    return id;
};

/* An area record's fill and outline by role, on every map: a use area is the
   use-area blue with its brighter outline, a recharge basin the recharge purple,
   a zone a line only (a management area the sand dashed line, any other zone the
   teal dotted line), its fill left clear so the area can still be clicked. A use
   area's fill is stronger when the map is zoomed far out: 0.5 at zoom 9, easing to
   0.35 from zoom 12, and its outline is thin when far out, so dense fields do not clog,
   and 2 px from zoom 14, when a field fills the map. No map passes its own opacity or
   width: every map takes these. */
OH2O.areas = {
    parcel:   { fill: 'useArea', fillOpacity: ['interpolate', ['linear'], ['zoom'], 9, 0.5, 12, 0.35], line: 'useAreaLine', width: ['interpolate', ['linear'], ['zoom'], 9, 0.8, 14, 2] },
    recharge: { fill: 'recharge', fillOpacity: 0.3, line: 'recharge', width: 2 },
    zone:     { fill: 'managementArea', fillOpacity: 0, line: 'managementArea', width: 2, dash: [4, 3],
                other: { line: 'serviceArea', width: 1.5, dash: [1, 2] } }
};
if (OH2O.symbologyPreview) {
    OH2O.areas.zone = { fill: 'managementArea', fillOpacity: 0, line: 'managementArea', width: 1.25, casing: 1.25,
                        other: { line: 'serviceArea', width: 1.25 } };
}
/* A line's dark casing, for an area whose spec names one (the width it adds on each side). */
OH2O.areaCasingPaint = function (key) {
    var a = OH2O.areas[key] || OH2O.areas.parcel;
    return { 'line-color': OH2O.colors.frameCasing, 'line-width': a.width + 2 * a.casing, 'line-opacity': 0.45 };
};
/* Round joins, so an outline traced from parcel corners has no spikes at its turns. */
OH2O.AREA_LINE_LAYOUT = { 'line-join': 'round', 'line-cap': 'round' };
/* One part of a kind of area's paint, from OH2O.areas: 'fill', 'outline' or, for a zone, 'other' (every
   zone that is not a management area). The Map page's own layer definitions, which carry the Layers
   panel's rows and filters, take their paint from here so a map never states a width or an opacity. */
OH2O.areaPaint = function (key, part) {
    var a = OH2O.areas[key] || OH2O.areas.parcel, C = OH2O.colors;
    if (part === 'fill') return { 'fill-color': C[a.fill], 'fill-opacity': a.fillOpacity };
    var spec = part === 'other' ? a.other : a;
    var p = { 'line-color': C[spec.line], 'line-width': spec.width, 'line-opacity': 0.9 };
    if (spec.dash) p['line-dasharray'] = spec.dash;
    return p;
};
/* The layer definitions for one kind of area: `<prefix>-fill` and `<prefix>-outline` (a zone also
   `<prefix>-outline-other`). opts: filter (fill and outline alike), panel: { fill, outline, other },
   extra keys merged into each definition, for a map whose layers carry the Layers panel's row. */
OH2O.areaDefs = function (prefix, source, key, opts) {
    opts = opts || {};
    var a = OH2O.areas[key] || OH2O.areas.parcel, panel = opts.panel || {}, defs = [];
    function add(def, extraFilter, extra) {
        var f = opts.filter && extraFilter ? ['all', opts.filter, extraFilter] : (extraFilter || opts.filter);
        if (f) def.filter = f;
        defs.push(Object.assign(def, extra || {}));
    }
    add({ id: prefix + '-fill', type: 'fill', source: source, paint: OH2O.areaPaint(key, 'fill') }, null, panel.fill);
    if (a.other) {
        var isMA = ['==', ['get', 'zone_type'], 'management_area'];
        var line = function (id, paint) {
            var def = { id: id, type: 'line', source: source, paint: paint };
            if (a.casing) def.layout = Object.assign({}, OH2O.AREA_LINE_LAYOUT);
            return def;
        };
        if (a.casing) add(line(prefix + '-outline-casing', OH2O.areaCasingPaint(key)), isMA,
                          panel.outline && { group: panel.outline.group, panelHidden: true, section: panel.outline.section });
        add(line(prefix + '-outline', OH2O.areaPaint(key, 'outline')), isMA, panel.outline);
        add(line(prefix + '-outline-other', OH2O.areaPaint(key, 'other')), ['!', isMA], panel.other);
    } else {
        add({ id: prefix + '-outline', type: 'line', source: source, paint: OH2O.areaPaint(key, 'outline') }, null, panel.outline);
    }
    return defs;
};
/* Adds the layers OH2O.areaDefs describes and returns their ids. opts: as areaDefs, and beforeId. */
OH2O.addAreaLayers = function (map, prefix, source, key, opts) {
    opts = opts || {};
    return OH2O.areaDefs(prefix, source, key, opts).map(function (def) {
        map.addLayer(def, opts.beforeId);
        return def.id;
    });
};

/* ── One popup for every map ──────────────────────────────────────────────
   The record's name as the popup's title, then its lines, then its links,
   styled by map-engine.css (.maplibregl-popup-content and .popup-line), never
   inline. A line is plain text, or { text, muted } for a quieter line, or
   { html } for markup the caller built from escaped parts. */
OH2O.escapeHtml = function (t) {
    return String(t == null ? '' : t).replace(/&/g, '&amp;').replace(/</g, '&lt;')
        .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
};
OH2O.popupHtml = function (o) {
    o = o || {};
    var esc = OH2O.escapeHtml, html = '<strong>' + esc(o.title) + '</strong>';
    (o.lines || []).forEach(function (l) {
        if (l == null || l === '') return;
        var obj = typeof l === 'object';
        html += '<div class="popup-line' + (obj && l.muted ? ' popup-line-muted' : '') + '">' +
            (obj ? (l.html != null ? l.html : esc(l.text)) : esc(l)) + '</div>';
    });
    (o.links || (o.link ? [o.link] : [])).forEach(function (k) {
        if (k && k.href) html += '<a href="' + esc(k.href) + '">' + esc(k.text) + '</a>';
    });
    return html;
};

/* ── Crop ET: the one shaded fill ─────────────────────────────────────────
   Five classes from pale straw (least) to deep blue (most): darker is more water
   used, as OpenET's own maps draw it. The breaks are fixed so a colour means the
   same depth every month: inches, 0 to 10 by 2 for a month and 0 to 50 by 10 for
   a water year. A field with no figure is a neutral grey with its own legend
   entry, never a ramp stop. */
OH2O.cropET = {
    RAMP: [OH2O.colors.cropEt1, OH2O.colors.cropEt2, OH2O.colors.cropEt3, OH2O.colors.cropEt4, OH2O.colors.cropEt5],
    BREAKS: { month: [0, 2, 4, 6, 8, 10], wy: [0, 10, 20, 30, 40, 50] },
    NO_FIGURE: OH2O.colors.noFigure
};

OH2O.FONT = ['Noto Sans Regular'];
OH2O.GLYPHS = 'https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf';
OH2O.SPRITE = 'https://tiles.openfreemap.org/sprites/ofm_f384/ofm';

/* ── Per-entity symbology + label rules ───────────────────────────────────
   color  : marker / accent color
   rampLo/rampHi : circle radius at zoom 9 and zoom 16 (interpolated)
   labelField : MapLibre expression for the label text
   labelMin   : zoom at which the label fades in (zoom-dependent labels)

   Five of these (pod, recharge, zone, drinking, station — every entity the
   overview maps draw) lead with ['get','label']: the geojson endpoint's map_label()-stripped name, with the code
   prefix a stored name like "MER-POD-004-DEMO Atwater Canal Headgate" carries
   dropped. `coalesce` falls through to the old expression when a feature has
   no `label` property at all (an older cached response, or an endpoint that
   does not send one), so nothing regresses; a facility's `label` is `null`
   rather than `""` when it has no name, for exactly that reason. `well` is
   untouched — its geojson endpoint does not carry `label` yet. */
OH2O.entities = {
    well:    { color: OH2O.colors.well,   rampLo: 3.5, rampHi: 8.5, labelMin: 10.5,
               labelField: ['coalesce', ['get','name'], ['get','well_registration_id'], 'Well'] },
    pod:     { color: OH2O.colors.pod,   rampLo: 3.5, rampHi: 8.5, labelMin: 10.5,
               labelField: ['coalesce', ['get','label'], ['get','name'], 'POD'] },
    station: { color: OH2O.colors.station,    rampLo: 3.5, rampHi: 8.5, labelMin: 10.5,
               labelField: ['coalesce', ['get','label'], ['get','station_name'], ['get','external_station_id'], 'Station'] },
    recharge:{ color: OH2O.colors.recharge, rampLo: 4.5, rampHi: 10,  labelMin: 10.5,
               labelField: ['coalesce', ['get','label'], ['get','name'], ['get','site_type'], 'Recharge'] },
    // Drinking-water facilities: a light-blue ring, because on the district map
    // a facility lands on the SAME coordinates as its well (one physical
    // feature seen from two sides), so the ring sits around the well's circle.
    drinking:{ color: OH2O.colors.drinking, rampLo: 3.5, rampHi: 8.5, labelMin: 10.5,
               labelField: ['coalesce', ['get','label'], ['get','name'], ['get','facility_id'], 'Facility'] },
    parcel:  { color: OH2O.colors.useArea,   labelMin: 10.5,
               labelField: ['get','parcel_number'] },
    zone:    { color: OH2O.colors.managementArea,  labelMin: 9,
               labelField: ['coalesce', ['get','label'], ['get','name']] },
    boundary:{ color: OH2O.colors.frame,   labelMin: 8,
               labelField: ['get','name'] },
    hydrography:{ color: OH2O.colors.river, labelMin: 11,
               labelField: ['coalesce', ['get','name'], ['get','feature_type'], 'Waterway'] }
};
/* PREVIEW, with the valley symbology above: a record's name waits until zoom 12, where
   the marks have room, so a district view shows the marks and the area names only. */
if (OH2O.symbologyPreview) {
    ['well', 'pod', 'station', 'recharge', 'drinking', 'parcel'].forEach(function (k) { OH2O.entities[k].labelMin = 12; });
}

OH2O.labelPaint = function () {
    return {
        'text-color': OH2O.colors.frame,
        'text-halo-color': OH2O.colors.frameCasing,
        'text-halo-width': 1.5,
        'text-halo-blur': 0.4
    };
};

/* full symbol layer for a zoom-dependent point label */
OH2O.makeLabelLayer = function (id, source, key, opts) {
    opts = opts || {};
    var e = OH2O.entities[key] || {};
    var def = {
        id: id, type: 'symbol', source: source,
        minzoom: opts.minzoom != null ? opts.minzoom : (e.labelMin || 13),
        layout: Object.assign({
            'text-field': opts.field || e.labelField || ['get', 'name'],
            'text-font': OH2O.FONT,
            'text-size': ['interpolate', ['linear'], ['zoom'], 12, 10, 16, 13],
            'text-offset': opts.offset || [0, 1.1],
            'text-anchor': opts.anchor || 'top',
            'text-optional': true,
            'text-allow-overlap': false,
            'text-padding': 4,
            'symbol-sort-key': opts.sortKey || 1
        }, opts.layout || {}),
        paint: OH2O.labelPaint()
    };
    if (opts.filter) def.filter = opts.filter;
    return def;
};

/* ── A source's use areas, shown when it is picked ────────────────────────
   The links from each well and point of diversion to the use areas it serves are
   not drawn all the time (88 of them crossed the demonstration's map). A click on
   a well or a point of diversion outlines its use areas, draws a line to each
   with its share beside the line's end, and its popup lists the shares: all of
   them up to six, otherwise the first SHARES_SHOWN and a line for the rest. The
   lines come from geography:tie_lines_geojson, which ends each one at a point
   inside its use area. A click anywhere else clears the pick. */
OH2O.SHARES_SHOWN = 5;
OH2O._shares = { map: null, words: null };
OH2O._sharesOf = function (type, pk) {
    var map = OH2O._shares.map, src = map && map.getSource('tie-lines');
    var d = src && src.serialize && src.serialize().data;
    return ((d && d.features) || []).filter(function (f) {
        return pk != null && f.properties.source_type === type && String(f.properties.source_id) === String(pk);
    }).sort(function (a, b) { return b.properties.fraction - a.properties.fraction; });
};
/* The popup's shares block for a well ('gw') or a point of diversion ('sw'). */
OH2O.shareRows = function (type, pk) {
    var w = OH2O._shares.words, rows = OH2O._sharesOf(type, pk);
    if (!w || !rows.length) return '';
    var cut = rows.length > OH2O.SHARES_SHOWN + 1;
    var shown = cut ? rows.slice(0, OH2O.SHARES_SHOWN) : rows;
    var esc = function (t) { var e = document.createElement('span'); e.textContent = t; return e.innerHTML; };
    return '<div class="popup-shares"><div class="popup-shares-head">' + esc(type === 'gw' ? w.wellHead : w.podHead) + '</div>' +
        shown.map(function (f) {
            return '<div class="popup-share"><span>' + esc(f.properties.parcel_number) + '</span><span>' +
                Math.round(f.properties.fraction * 100) + '%</span></div>';
        }).join('') +
        (cut ? '<div class="popup-shares-more">' + esc(w.more.replace('N', String(rows.length - OH2O.SHARES_SHOWN))) + '</div>' : '') +
        '</div>';
};
/* Where a picked source's popup goes: beside the box that holds the well or point of
   diversion and every use area it serves, never over them. The sides are tried in
   turn (left, right, below, above); the first where the whole popup fits on the map,
   clear of the toolbar and the Layers panel, wins, with the popup's tip on that edge
   of the box. When no side fits (a group that fills the screen), the map jumps to
   frame the group with the popup's width kept free on the left, the side away from
   the panel. No animation: the camera only moves when it has to, and then at once. */
OH2O._groupBox = function (map, type, pk, coords) {
    var rows = OH2O._sharesOf(type, pk);
    if (!rows.length) return null;
    var ids = {}; rows.forEach(function (f) { ids[f.properties.parcel_id] = true; });
    var src = map.getSource('parcels'), d = src && src.serialize && src.serialize().data;
    var pts = [coords];
    ((d && d.features) || []).forEach(function (f) {
        if (!ids[f.properties.pk] || !f.geometry) return;
        (function walk(c) { if (typeof c[0] === 'number') pts.push(c); else c.forEach(walk); })(f.geometry.coordinates);
    });
    var west = Infinity, south = Infinity, east = -Infinity, north = -Infinity;
    pts.forEach(function (c) { west = Math.min(west, c[0]); east = Math.max(east, c[0]); south = Math.min(south, c[1]); north = Math.max(north, c[1]); });
    var box = [[west, south], [east, north]];
    box.source = coords;
    return box;
};
OH2O._freeArea = function (map) {
    var c = map.getContainer().getBoundingClientRect();
    var area = { left: 10, top: 10, right: c.width - 10, bottom: c.height - 10 };
    var tb = document.getElementById('toolbar'), panel = document.getElementById('controls');
    if (tb) { var t = tb.getBoundingClientRect(); area.top = Math.max(area.top, t.bottom - c.top + 8); }
    if (panel && panel.offsetParent) { var p = panel.getBoundingClientRect(); area.right = Math.min(area.right, p.left - c.left - 10); }
    return area;
};
OH2O._placeBeside = function (map, popup, box, w, h) {
    var a = map.project(box[0]), b = map.project(box[1]);
    var minX = Math.min(a.x, b.x), maxX = Math.max(a.x, b.x), minY = Math.min(a.y, b.y), maxY = Math.max(a.y, b.y);
    var f = OH2O._freeArea(map), gap = 12;
    var clamp = function (v, lo, hi) { return Math.max(lo, Math.min(hi, v)); };
    var src = map.project(box.source), midY = clamp(src.y, f.top + h / 2, f.bottom - h / 2);
    var midX = clamp((minX + maxX) / 2, f.left + w / 2, f.right - w / 2);
    var sides = [
        { anchor: 'right',  at: [minX - gap, midY], fits: minX - gap - w >= f.left && f.bottom - f.top >= h },
        { anchor: 'left',   at: [maxX + gap, midY], fits: maxX + gap + w <= f.right && f.bottom - f.top >= h },
        { anchor: 'top',    at: [midX, maxY + gap], fits: maxY + gap + h <= f.bottom && f.right - f.left >= w },
        { anchor: 'bottom', at: [midX, minY - gap], fits: minY - gap - h >= f.top && f.right - f.left >= w }
    ];
    for (var i = 0; i < sides.length; i++) {
        if (sides[i].fits) {
            OH2O._setAnchor(popup, sides[i].anchor); popup.setLngLat(map.unproject(sides[i].at));
            // Beside the group its tip would point at open ground, not at the source: no tip.
            popup.addClassName('popup-beside');
            return true;
        }
    }
    return false;
};
OH2O._setAnchor = function (popup, anchor) {
    // MapLibre keeps the anchor in its options; setting it and re-placing the popup is the public way round.
    popup.options.anchor = anchor;
};
OH2O.placePopup = function (map, popup, layerId, props, coords) {
    var type = layerId === 'wells-points' ? 'gw' : layerId === 'pods-points' ? 'sw' : null;
    if (!type) return;
    var box = OH2O._groupBox(map, type, props.pk, coords);
    if (!box) return;
    var el = popup.getElement(), w = el.offsetWidth, h = el.offsetHeight;
    if (OH2O._placeBeside(map, popup, box, w, h)) return;
    var c = map.getContainer().getBoundingClientRect(), f = OH2O._freeArea(map);
    map.fitBounds(box, { duration: 0, maxZoom: Math.max(map.getZoom(), 13),
        padding: { left: f.left + w + 40, right: (c.width - f.right) + 30, top: f.top + 20, bottom: 30 } });
    if (!OH2O._placeBeside(map, popup, box, w, h)) {
        OH2O._setAnchor(popup, 'right'); popup.addClassName('popup-beside');
        popup.setLngLat(map.unproject([map.project(box[0]).x - 12, c.height / 2]));
    }
};

/* Mount the pick on the Map page. `words`: { podHead, wellHead, more } (more carries N). */
OH2O.mountSourceShares = function (map, words) {
    OH2O._shares = { map: map, words: words };
    var EMPTY = { type: 'FeatureCollection', features: [] };
    var C = OH2O.colors;
    function ready() {
        if (!map.getSource('tie-lines') || !map.getLayer('parcels-outline')) return window.setTimeout(ready, 100);
        map.addSource('sel-lines', { type: 'geojson', data: EMPTY });
        map.addSource('sel-ends', { type: 'geojson', data: EMPTY });
        var below = map.getLayer('parcels-label') ? 'parcels-label' : undefined;
        map.addLayer({ id: 'sel-use-areas', type: 'line', source: 'parcels',
            filter: ['in', ['get', 'pk'], ['literal', []]],
            paint: { 'line-color': C.selection, 'line-width': 3 } }, below);
        map.addLayer({ id: 'sel-lines-casing', type: 'line', source: 'sel-lines',
            paint: { 'line-color': C.frameCasing, 'line-width': 4, 'line-opacity': 0.6 } }, below);
        map.addLayer({ id: 'sel-lines', type: 'line', source: 'sel-lines',
            paint: { 'line-color': ['match', ['get', 'source_type'], 'gw', C.well, C.pod], 'line-width': 1.75 } }, below);
        map.addLayer({ id: 'sel-ends-label', type: 'symbol', source: 'sel-ends',
            layout: { 'text-field': ['concat', ['to-string', ['round', ['*', ['get', 'fraction'], 100]]], '%'],
                      'text-font': OH2O.FONT, 'text-size': 13, 'text-allow-overlap': true, 'text-offset': [0, -1.1] },
            paint: { 'text-color': C.selection, 'text-halo-color': C.frameCasing, 'text-halo-width': 2 } });
        function select(type, pk) {
            var feats = OH2O._sharesOf(type, pk);
            map.getSource('sel-lines').setData({ type: 'FeatureCollection', features: feats });
            map.getSource('sel-ends').setData({ type: 'FeatureCollection', features: feats.map(function (f) {
                var c = f.geometry.coordinates;
                return { type: 'Feature', properties: f.properties, geometry: { type: 'Point', coordinates: c[c.length - 1] } };
            }) });
            map.setFilter('sel-use-areas', ['in', ['get', 'pk'], ['literal', feats.map(function (f) { return f.properties.parcel_id; })]]);
            // While a source is picked, only its own name and its use areas' names stay on the map,
            // so the lines and shares are not read through other wells' and fields' labels.
            var picked = feats.length ? String(pk) : null;
            var only = function (id, expr) {
                if (!map.getLayer(id)) return;
                if (!(id in base)) base[id] = map.getFilter(id) || null;
                map.setFilter(id, picked ? (base[id] ? ['all', base[id], expr] : expr) : base[id]);
            };
            var ids = feats.map(function (f) { return f.properties.parcel_id; });
            only('parcels-label', ['in', ['get', 'pk'], ['literal', ids]]);
            only('wells-label', type === 'gw' ? ['==', ['to-string', ['get', 'pk']], picked || ''] : ['==', ['get', 'pk'], -1]);
            only('pods-label', type === 'sw' ? ['==', ['to-string', ['get', 'pk']], picked || ''] : ['==', ['get', 'pk'], -1]);
        }
        var base = {};
        OH2O.selectSource = select;
        map.on('click', function (e) {
            var layers = ['pods-points', 'wells-points'].filter(function (l) { return map.getLayer(l); });
            var hit = layers.length ? map.queryRenderedFeatures(e.point, { layers: layers }) : [];
            if (!hit.length) { select(null, null); return; }
            select(hit[0].layer.id === 'wells-points' ? 'gw' : 'sw', hit[0].properties.pk);
        });
    }
    ready();
};

/* ── Detail mini-map decorators ────────────────────────────────────────────
   The seven entity detail pages each mount their own MapLibre map zoomed to a
   single feature (or a handful). These two helpers give those maps the same
   always-on label + click popup the full map has, without repeating the layer
   boilerplate in every template. Call both inside the map's 'load' handler,
   after the source + circle/fill layers are added. */

/* Always-on symbol label for a detail map. Reuses makeLabelLayer + labelPaint
   so text/halo match the full map; minzoom 0 because the map is already framed
   on the feature. Collision detection (text-allow-overlap:false) declutters a
   multi-feature map (e.g. a water right's several PODs). */
OH2O.addDetailLabel = function (map, source, key, opts) {
    opts = opts || {};
    var layer = OH2O.makeLabelLayer(
        opts.id || (source + '-label'), source, key,
        Object.assign({ minzoom: 0 }, opts)
    );
    map.addLayer(layer);
    return layer.id;
};

/* Bind a click popup (+ pointer cursor) to one or more layers. htmlFn receives
   the clicked feature's properties and returns the popup HTML. Anchors the
   popup at the click point, which reads correctly for points and polygons. */
OH2O.attachPopup = function (map, layerIds, htmlFn) {
    if (!Array.isArray(layerIds)) layerIds = [layerIds];
    layerIds.forEach(function (id) {
        map.on('click', id, function (e) {
            var f = e.features && e.features[0];
            if (!f) return;
            new maplibregl.Popup({ closeButton: true, maxWidth: '260px' })
                .setLngLat(e.lngLat)
                .setHTML(htmlFn(f.properties || {}))
                .addTo(map);
        });
        map.on('mouseenter', id, function () { map.getCanvas().style.cursor = 'pointer'; });
        map.on('mouseleave', id, function () { map.getCanvas().style.cursor = ''; });
    });
};

/* ── The overview map follows its list ───────────────────────────────────
   An overview page's results partial emits the WHOLE filtered queryset's pks
   (before pagination) as <script id="results-map-pks" type="application/json">.
   The map keeps ONE unfiltered source (one fetch per page load; the geojson
   endpoints take no parameter) and this helper filters the named layers to
   those pks and re-frames on them: once now, and again after every htmx swap
   of #results. The count line comes from the server (the card head, swapped
   out of band by the same response); this touches only the map. opts:
     layers      layer ids to filter (glow, dots, label; or fill, outline, label)
     source      the geojson source id, read back for the re-frame when `data`
                 is not given
     data        the FeatureCollection the source was built from (optional)
     pksEl       id of the json_script element (default 'results-map-pks')
     resultsEl   id of the htmx target whose swaps re-run this (default 'results')
     padding     fitBounds padding (default 40)
     maxZoom     fitBounds maxZoom (default 13)
     singleZoom  zoom for a lone point (default 11)
   Every feature must carry `pk` in its properties. No pks element on the page
   (a list not yet wired): the layers stay unfiltered and the frame takes every
   feature. An empty list filters everything out and keeps the frame. */
OH2O.followResults = function (map, opts) {
    opts = opts || {};
    var pksEl = opts.pksEl || 'results-map-pks';
    var resultsEl = opts.resultsEl || 'results';
    var padding = opts.padding != null ? opts.padding : 40;
    var maxZoom = opts.maxZoom != null ? opts.maxZoom : 13;
    var singleZoom = opts.singleZoom != null ? opts.singleZoom : 11;

    function readPks() {
        var el = document.getElementById(pksEl);
        if (!el) return null;
        try {
            var v = JSON.parse(el.textContent);
            return Array.isArray(v) ? v : null;
        } catch (e) { return null; }
    }
    function features() {
        if (opts.data && opts.data.features) return opts.data.features;
        var src = map.getSource(opts.source);
        var s = src && src.serialize && src.serialize();
        return (s && s.data && s.data.features) || [];
    }
    function frame(feats) {
        var bounds = OH2O._geojsonBounds({ features: feats });
        if (!bounds) return;                                   // nothing left: keep the frame
        var spanLon = bounds[1][0] - bounds[0][0];
        var spanLat = bounds[1][1] - bounds[0][1];
        if (spanLon < 1e-6 && spanLat < 1e-6) {
            map.easeTo({ center: bounds[0], zoom: singleZoom });
        } else {
            map.fitBounds(bounds, { padding: padding, maxZoom: maxZoom });
        }
    }
    // Each layer's OWN filter (the recharge dots layer keeps only Point
    // geometry, for one) is read once and ANDed with the pk filter. Replacing
    // it wholesale put a circle on every polygon vertex of every basin.
    // A legacy filter (['==', '$type', 'Point']) cannot sit inside an
    // expression ['all', ...]: MapLibre rejects the pair and keeps the old
    // filter, silently. Translate the one legacy shape this codebase uses.
    function asExpression(f) {
        if (!f) return null;
        if (f.length === 3 && f[1] === '$type') return [f[0], ['geometry-type'], f[2]];
        if (f.length === 3 && typeof f[1] === 'string' && f[1].charAt(0) !== '$' && !Array.isArray(f[2])) {
            return [f[0], ['get', f[1]], f[2]];
        }
        return f;
    }
    var ownFilters = {};
    (opts.layers || []).forEach(function (id) {
        if (map.getLayer(id)) ownFilters[id] = asExpression(map.getFilter(id));
    });
    function apply() {
        var pks = readPks();
        var pkFilter = pks === null ? null : ['in', ['get', 'pk'], ['literal', pks]];
        (opts.layers || []).forEach(function (id) {
            if (!map.getLayer(id)) return;
            var own = ownFilters[id];
            var filter = pkFilter === null ? own : (own ? ['all', own, pkFilter] : pkFilter);
            map.setFilter(id, filter);
        });
        var feats = features();
        if (pks !== null) {
            var keep = {};
            pks.forEach(function (pk) { keep[String(pk)] = true; });
            feats = feats.filter(function (f) { return f.properties && keep[String(f.properties.pk)]; });
        }
        frame(feats);
    }
    apply();
    document.body.addEventListener('htmx:afterSwap', function (e) {
        if (e.detail && e.detail.target && e.detail.target.id === resultsEl) apply();
    });
    return apply;
};

/* ── Dark vector basemap (recolored OpenFreeMap) ─────────────────────────── */
OH2O._DARK_SOURCES = {"ne2_shaded": {"maxzoom": 6, "tileSize": 256, "tiles": ["https://tiles.openfreemap.org/natural_earth/ne2sr/{z}/{x}/{y}.png"], "type": "raster"}, "openmaptiles": {"type": "vector", "url": "https://tiles.openfreemap.org/planet"}};
OH2O._DARK_LAYERS  = [{"id": "background", "type": "background", "paint": {"background-color": "#0A0F14"}}, {"id": "water", "type": "fill", "source": "openmaptiles", "source-layer": "water", "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["!=", ["get", "brunnel"], "tunnel"]], "paint": {"fill-antialias": false, "fill-color": "#0e2a3e"}}, {"id": "landcover_ice_shelf", "type": "fill", "source": "openmaptiles", "source-layer": "landcover", "maxzoom": 8, "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["==", ["get", "subclass"], "ice_shelf"]], "paint": {"fill-color": "rgb(12,12,12)", "fill-opacity": 0.7}}, {"id": "landcover_glacier", "type": "fill", "source": "openmaptiles", "source-layer": "landcover", "maxzoom": 8, "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["==", ["get", "subclass"], "glacier"]], "paint": {"fill-color": "hsl(0,1%,2%)", "fill-opacity": ["interpolate", ["linear"], ["zoom"], 0, 1, 8, 0.5]}}, {"id": "landuse_residential", "type": "fill", "source": "openmaptiles", "source-layer": "landuse", "maxzoom": 9, "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["==", ["get", "class"], "residential"]], "paint": {"fill-color": "#080b10", "fill-opacity": 0.4}}, {"id": "landcover_wood", "type": "fill", "source": "openmaptiles", "source-layer": "landcover", "minzoom": 10, "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["==", ["get", "class"], "wood"]], "paint": {"fill-color": "#0a130e", "fill-opacity": ["interpolate", ["exponential", 0.3], ["zoom"], 8, 0, 10, 0.8, 13, 0.4], "fill-pattern": "wood-pattern", "fill-translate": [0, 0]}}, {"id": "landuse_park", "type": "fill", "source": "openmaptiles", "source-layer": "landuse", "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["==", ["get", "class"], "park"]], "paint": {"fill-color": "#0b150e"}}, {"id": "waterway", "type": "line", "source": "openmaptiles", "source-layer": "waterway", "filter": ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], "paint": {"line-color": "#2f6f99"}}, {"id": "water_name", "type": "symbol", "source": "openmaptiles", "source-layer": "water_name", "filter": ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], "layout": {"symbol-placement": "line", "symbol-spacing": 500, "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-rotation-alignment": "map", "text-size": 12}, "paint": {"text-color": "#7fb0d0", "text-halo-color": "#040608", "text-halo-width": 1.2}}, {"id": "building", "type": "fill", "source": "openmaptiles", "source-layer": "building", "minzoom": 12, "filter": ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], "paint": {"fill-antialias": true, "fill-color": "#0b0e14", "fill-outline-color": "rgb(27 ,27 ,29)"}}, {"id": "aeroway-taxiway", "type": "line", "source": "openmaptiles", "source-layer": "aeroway", "minzoom": 12, "filter": ["match", ["get", "class"], ["taxiway"], true, false], "layout": {"line-cap": "round", "line-join": "round"}, "paint": {"line-color": "#181818", "line-opacity": 1, "line-width": ["interpolate", ["exponential", 1.55], ["zoom"], 13, 1.8, 20, 20]}}, {"id": "aeroway-runway-casing", "type": "line", "source": "openmaptiles", "source-layer": "aeroway", "minzoom": 11, "filter": ["match", ["get", "class"], ["runway"], true, false], "layout": {"line-cap": "round", "line-join": "round"}, "paint": {"line-color": "rgba(60,60,60,0.8)", "line-opacity": 1, "line-width": ["interpolate", ["exponential", 1.5], ["zoom"], 11, 5, 17, 55]}}, {"id": "aeroway-area", "type": "fill", "source": "openmaptiles", "source-layer": "aeroway", "minzoom": 4, "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["match", ["get", "class"], ["runway", "taxiway"], true, false]], "paint": {"fill-color": "#000", "fill-opacity": 1}}, {"id": "aeroway-runway", "type": "line", "source": "openmaptiles", "source-layer": "aeroway", "minzoom": 11, "filter": ["all", ["match", ["get", "class"], ["runway"], true, false], ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false]], "layout": {"line-cap": "round", "line-join": "round"}, "paint": {"line-color": "#000", "line-opacity": 1, "line-width": ["interpolate", ["exponential", 1.5], ["zoom"], 11, 4, 17, 50]}}, {"id": "road_area_pier", "type": "fill", "source": "openmaptiles", "source-layer": "transportation", "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["==", ["get", "class"], "pier"]], "paint": {"fill-antialias": true, "fill-color": "rgb(12,12,12)"}}, {"id": "road_pier", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["match", ["get", "class"], ["pier"], true, false]], "layout": {"line-cap": "round", "line-join": "round"}, "paint": {"line-color": "rgb(12,12,12)", "line-width": ["interpolate", ["exponential", 1.2], ["zoom"], 15, 1, 17, 4]}}, {"id": "highway_path", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["==", ["get", "class"], "path"]], "layout": {"line-cap": "round", "line-join": "round"}, "paint": {"line-color": "#161b22", "line-dasharray": [1.5, 1.5], "line-opacity": 0.9, "line-width": ["interpolate", ["exponential", 1.2], ["zoom"], 13, 1, 20, 10]}}, {"id": "highway_minor", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 8, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["match", ["get", "class"], ["minor", "service", "track"], true, false]], "layout": {"line-cap": "round", "line-join": "round"}, "paint": {"line-color": "#1c222b", "line-opacity": 0.9, "line-width": ["interpolate", ["exponential", 1.55], ["zoom"], 13, 1.8, 20, 20]}}, {"id": "highway_major_casing", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 11, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["match", ["get", "class"], ["primary", "secondary", "tertiary", "trunk"], true, false]], "layout": {"line-cap": "butt", "line-join": "miter"}, "paint": {"line-color": "#11151b", "line-dasharray": [12, 0], "line-width": ["interpolate", ["exponential", 1.3], ["zoom"], 10, 3, 20, 23]}}, {"id": "highway_major_inner", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 11, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["match", ["get", "class"], ["primary", "secondary", "tertiary", "trunk"], true, false]], "layout": {"line-cap": "round", "line-join": "round"}, "paint": {"line-color": "#2a323d", "line-width": ["interpolate", ["exponential", 1.3], ["zoom"], 10, 2, 20, 20]}}, {"id": "highway_major_subtle", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 6, "maxzoom": 11, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["match", ["get", "class"], ["primary", "secondary", "tertiary", "trunk"], true, false]], "layout": {"line-cap": "round", "line-join": "round"}, "paint": {"line-color": "#222a33", "line-width": ["interpolate", ["linear"], ["zoom"], 6, 0, 8, 2]}}, {"id": "highway_motorway_casing", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 6, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["==", ["get", "class"], "motorway"]], "layout": {"line-cap": "butt", "line-join": "miter"}, "paint": {"line-color": "#11151b", "line-dasharray": [2, 0], "line-opacity": 1, "line-width": ["interpolate", ["exponential", 1.4], ["zoom"], 5.8, 0, 6, 3, 20, 40]}}, {"id": "highway_motorway_inner", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 6, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["==", ["get", "class"], "motorway"]], "layout": {"line-cap": "round", "line-join": "round"}, "paint": {"line-color": "#33414e", "line-width": ["interpolate", ["exponential", 1.4], ["zoom"], 4, 2, 6, 1.3, 20, 30]}}, {"id": "road_oneway", "type": "symbol", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 15, "filter": ["==", ["get", "oneway"], 1], "layout": {"icon-image": "oneway", "icon-padding": 2, "icon-rotate": 0, "icon-rotation-alignment": "map", "icon-size": ["interpolate", ["linear"], ["zoom"], 15, 0.5, 19, 1], "symbol-placement": "line", "symbol-spacing": 200}, "paint": {"icon-opacity": 0.5}}, {"id": "road_oneway_opposite", "type": "symbol", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 15, "filter": ["==", ["get", "oneway"], -1], "layout": {"icon-image": "oneway", "icon-padding": 2, "icon-rotate": 180, "icon-rotation-alignment": "map", "icon-size": ["interpolate", ["linear"], ["zoom"], 15, 0.5, 19, 1], "symbol-placement": "line", "symbol-spacing": 200}, "paint": {"icon-opacity": 0.5}}, {"id": "highway_motorway_subtle", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "maxzoom": 6, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["==", ["get", "class"], "motorway"]], "layout": {"line-cap": "round", "line-join": "round"}, "paint": {"line-color": "#2a3743", "line-width": ["interpolate", ["exponential", 1.4], ["zoom"], 4, 2, 6, 1.3]}}, {"id": "railway_transit", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 16, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["==", ["get", "class"], "transit"], ["match", ["get", "brunnel"], ["tunnel"], false, true]]], "layout": {"line-join": "round"}, "paint": {"line-color": "#1b212a", "line-width": 3}}, {"id": "railway_transit_dashline", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 16, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["==", ["get", "class"], "transit"], ["match", ["get", "brunnel"], ["tunnel"], false, true]]], "layout": {"line-join": "round"}, "paint": {"line-color": "rgb(12,12,12)", "line-dasharray": [3, 3], "line-width": 2}}, {"id": "railway_minor", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 16, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["==", ["get", "class"], "rail"], ["has", "service"]]], "layout": {"line-join": "round"}, "paint": {"line-color": "#1b212a", "line-width": 3}}, {"id": "railway_minor_dashline", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 16, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["==", ["get", "class"], "rail"], ["has", "service"]]], "layout": {"line-join": "round"}, "paint": {"line-color": "rgb(12,12,12)", "line-dasharray": [3, 3], "line-width": 2}}, {"id": "railway", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 13, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["==", ["get", "class"], "rail"], ["!", ["has", "service"]]], "layout": {"line-join": "round"}, "paint": {"line-color": "#222831", "line-width": ["interpolate", ["exponential", 1.3], ["zoom"], 16, 3, 20, 7]}}, {"id": "railway_dashline", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 13, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["==", ["get", "class"], "rail"], ["!", ["has", "service"]]], "layout": {"line-join": "round"}, "paint": {"line-color": "rgb(12,12,12)", "line-dasharray": [3, 3], "line-width": ["interpolate", ["exponential", 1.3], ["zoom"], 16, 2, 20, 6]}}, {"id": "highway_name_other", "type": "symbol", "source": "openmaptiles", "source-layer": "transportation_name", "filter": ["all", ["!=", ["get", "class"], "motorway"], ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false]], "layout": {"symbol-placement": "line", "symbol-spacing": 350, "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], " ", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-max-angle": 30, "text-pitch-alignment": "viewport", "text-rotation-alignment": "map", "text-size": 10, "text-transform": "uppercase"}, "paint": {"text-color": "#6b7f94", "text-halo-blur": 0, "text-halo-color": "#040608", "text-halo-width": 1.0, "text-translate": [0, 0]}}, {"id": "highway_name_motorway", "type": "symbol", "source": "openmaptiles", "source-layer": "transportation_name", "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["==", ["get", "class"], "motorway"]], "layout": {"symbol-placement": "line", "symbol-spacing": 350, "text-field": ["to-string", ["get", "ref"]], "text-font": ["Noto Sans Regular"], "text-pitch-alignment": "viewport", "text-rotation-alignment": "viewport", "text-size": 10}, "paint": {"text-color": "#7d91a6", "text-translate": [0, 2], "text-halo-color": "#040608", "text-halo-width": 1.0}}, {"id": "boundary_state", "type": "line", "source": "openmaptiles", "source-layer": "boundary", "filter": ["==", ["get", "admin_level"], 4], "layout": {"line-cap": "round", "line-join": "round"}, "paint": {"line-blur": 0.4, "line-color": "#3a4654", "line-dasharray": [2, 2], "line-opacity": 1, "line-width": ["interpolate", ["exponential", 1.3], ["zoom"], 3, 1, 22, 15]}}, {"id": "boundary_country_z0-4", "type": "line", "source": "openmaptiles", "source-layer": "boundary", "maxzoom": 5, "filter": ["all", ["==", ["get", "admin_level"], 2], ["!", ["has", "claimed_by"]]], "layout": {"line-cap": "round", "line-join": "round"}, "paint": {"line-blur": ["interpolate", ["linear"], ["zoom"], 0, 0.4, 22, 4], "line-color": "#4a586a", "line-opacity": 1, "line-width": ["interpolate", ["exponential", 1.1], ["zoom"], 3, 1, 22, 20]}}, {"id": "boundary_country_z5-", "type": "line", "source": "openmaptiles", "source-layer": "boundary", "minzoom": 5, "filter": ["==", ["get", "admin_level"], 2], "layout": {"line-cap": "round", "line-join": "round"}, "paint": {"line-blur": ["interpolate", ["linear"], ["zoom"], 0, 0.4, 22, 4], "line-color": "#4a586a", "line-opacity": 1, "line-width": ["interpolate", ["exponential", 1.1], ["zoom"], 3, 1, 22, 20]}}, {"id": "place_other", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "maxzoom": 14, "filter": ["all", ["match", ["geometry-type"], ["MultiPoint", "Point"], true, false], ["match", ["get", "class"], ["hamlet", "isolated_dwelling", "neighbourhood"], true, false]], "layout": {"text-anchor": "center", "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-justify": "center", "text-offset": [0.5, 0], "text-size": 10, "text-transform": "uppercase"}, "paint": {"text-color": "#8899aa", "text-halo-blur": 0.5, "text-halo-color": "#040608", "text-halo-width": 1.3}}, {"id": "place_suburb", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "maxzoom": 15, "filter": ["all", ["match", ["geometry-type"], ["MultiPoint", "Point"], true, false], ["==", ["get", "class"], "suburb"]], "layout": {"text-anchor": "center", "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-justify": "center", "text-offset": [0.5, 0], "text-size": 10, "text-transform": "uppercase"}, "paint": {"text-color": "#8899aa", "text-halo-blur": 0.5, "text-halo-color": "#040608", "text-halo-width": 1.3}}, {"id": "place_village", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "maxzoom": 14, "filter": ["all", ["match", ["geometry-type"], ["MultiPoint", "Point"], true, false], ["==", ["get", "class"], "village"]], "layout": {"icon-size": 0.4, "text-anchor": "left", "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-justify": "left", "text-offset": [0.5, 0.2], "text-size": 10, "text-transform": "uppercase"}, "paint": {"icon-opacity": 0.7, "text-color": "#8899aa", "text-halo-blur": 0.5, "text-halo-color": "#040608", "text-halo-width": 1.3}}, {"id": "place_town", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "maxzoom": 15, "filter": ["all", ["match", ["geometry-type"], ["MultiPoint", "Point"], true, false], ["==", ["get", "class"], "town"]], "layout": {"icon-image": ["step", ["zoom"], "circle-11", 9, ""], "icon-size": 0.4, "text-anchor": ["step", ["zoom"], "left", 8, "center"], "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-justify": "left", "text-offset": [0.5, 0.2], "text-size": 10, "text-transform": "uppercase"}, "paint": {"icon-opacity": 0.7, "text-color": "#8899aa", "text-halo-blur": 0.5, "text-halo-color": "#040608", "text-halo-width": 1.3}}, {"id": "place_city", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "maxzoom": 14, "filter": ["all", ["match", ["geometry-type"], ["MultiPoint", "Point"], true, false], ["==", ["get", "class"], "city"], [">", ["get", "rank"], 3]], "layout": {"icon-image": ["step", ["zoom"], "circle-11", 9, ""], "icon-size": 0.4, "text-anchor": ["step", ["zoom"], "left", 8, "center"], "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-justify": "left", "text-offset": [0.5, 0.2], "text-size": 10, "text-transform": "uppercase"}, "paint": {"icon-opacity": 0.7, "text-color": "#8899aa", "text-halo-blur": 0.5, "text-halo-color": "#040608", "text-halo-width": 1.3}}, {"id": "place_city_large", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "maxzoom": 12, "filter": ["all", ["match", ["geometry-type"], ["MultiPoint", "Point"], true, false], ["<=", ["get", "rank"], 3], ["==", ["get", "class"], "city"]], "layout": {"icon-image": ["step", ["zoom"], "circle-11", 9, ""], "icon-size": 0.4, "text-anchor": ["step", ["zoom"], "left", 8, "center"], "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-justify": "left", "text-offset": [0.5, 0.2], "text-size": 14, "text-transform": "uppercase"}, "paint": {"icon-opacity": 0.7, "text-color": "#aab6c4", "text-halo-blur": 0.5, "text-halo-color": "#040608", "text-halo-width": 1.3}}, {"id": "place_state", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "maxzoom": 12, "filter": ["all", ["match", ["geometry-type"], ["MultiPoint", "Point"], true, false], ["==", ["get", "class"], "state"]], "layout": {"text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-size": 10, "text-transform": "uppercase"}, "paint": {"text-color": "#aab6c4", "text-halo-blur": 0.5, "text-halo-color": "#040608", "text-halo-width": 1.3}}, {"id": "place_country_other", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "maxzoom": 8, "filter": ["all", ["match", ["geometry-type"], ["MultiPoint", "Point"], true, false], ["==", ["get", "class"], "country"], ["!", ["has", "iso_a2"]]], "layout": {"text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-size": ["interpolate", ["linear"], ["zoom"], 0, 9, 1, 11], "text-transform": "uppercase"}, "paint": {"text-color": "#8899aa", "text-halo-color": "#040608", "text-halo-width": 1.3, "text-halo-blur": 0.5}}, {"id": "place_country_minor", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "maxzoom": 8, "filter": ["all", ["match", ["geometry-type"], ["MultiPoint", "Point"], true, false], ["==", ["get", "class"], "country"], [">=", ["get", "rank"], 2], ["has", "iso_a2"]], "layout": {"text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-size": ["interpolate", ["linear"], ["zoom"], 0, 10, 6, 12], "text-transform": "uppercase"}, "paint": {"text-color": "#aab6c4", "text-halo-color": "#040608", "text-halo-width": 1.3, "text-halo-blur": 0.5}}, {"id": "place_country_major", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "maxzoom": 6, "filter": ["all", ["match", ["geometry-type"], ["MultiPoint", "Point"], true, false], ["<=", ["get", "rank"], 1], ["==", ["get", "class"], "country"], ["has", "iso_a2"]], "layout": {"text-anchor": "center", "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-size": ["interpolate", ["exponential", 1.4], ["zoom"], 0, 10, 3, 12, 4, 14], "text-transform": "uppercase"}, "paint": {"text-color": "#aab6c4", "text-halo-color": "#040608", "text-halo-width": 1.3, "text-halo-blur": 0.5}}];
OH2O._DARK_LAYER_IDS = ["water", "landcover_ice_shelf", "landcover_glacier", "landuse_residential", "landcover_wood", "landuse_park", "waterway", "water_name", "building", "aeroway-taxiway", "aeroway-runway-casing", "aeroway-area", "aeroway-runway", "road_area_pier", "road_pier", "highway_path", "highway_minor", "highway_major_casing", "highway_major_inner", "highway_major_subtle", "highway_motorway_casing", "highway_motorway_inner", "road_oneway", "road_oneway_opposite", "highway_motorway_subtle", "railway_transit", "railway_transit_dashline", "railway_minor", "railway_minor_dashline", "railway", "railway_dashline", "highway_name_other", "highway_name_motorway", "boundary_state", "boundary_country_z0-4", "boundary_country_z5-", "place_other", "place_suburb", "place_village", "place_town", "place_city", "place_city_large", "place_state", "place_country_other", "place_country_minor", "place_country_major"];

/* Light vector basemap: OpenFreeMap's Positron layers (three road-shield layers left out) in the
   paper colours of the light theme. Every id starts with light- because Positron and the dark style
   share ids such as water. Both read the one openmaptiles source, so the second style costs no tiles
   until it shows. */
OH2O._LIGHT_LAYERS = [{"id": "light-background", "type": "background", "paint": {"background-color": "#EFECE4"}, "layout": {"visibility": "none"}}, {"id": "light-park", "type": "fill", "source": "openmaptiles", "source-layer": "park", "filter": ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], "paint": {"fill-color": "#E3E6D8"}, "layout": {"visibility": "none"}}, {"id": "light-water", "type": "fill", "source": "openmaptiles", "source-layer": "water", "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["!=", ["get", "brunnel"], "tunnel"]], "paint": {"fill-antialias": true, "fill-color": "#C3D7E0"}, "layout": {"visibility": "none"}}, {"id": "light-landcover_ice_shelf", "type": "fill", "source": "openmaptiles", "source-layer": "landcover", "maxzoom": 8, "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["==", ["get", "subclass"], "ice_shelf"]], "paint": {"fill-color": "hsl(0,0%,98%)", "fill-opacity": 0.7}, "layout": {"visibility": "none"}}, {"id": "light-landcover_glacier", "type": "fill", "source": "openmaptiles", "source-layer": "landcover", "maxzoom": 8, "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["==", ["get", "subclass"], "glacier"]], "paint": {"fill-color": "hsl(0,0%,98%)", "fill-opacity": ["interpolate", ["linear"], ["zoom"], 0, 1, 8, 0.5]}, "layout": {"visibility": "none"}}, {"id": "light-landuse_residential", "type": "fill", "source": "openmaptiles", "source-layer": "landuse", "maxzoom": 16, "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["==", ["get", "class"], "residential"]], "paint": {"fill-color": "#E8E3D8", "fill-opacity": ["interpolate", ["exponential", 0.6], ["zoom"], 8, 0.8, 9, 0.6]}, "layout": {"visibility": "none"}}, {"id": "light-landcover_wood", "type": "fill", "source": "openmaptiles", "source-layer": "landcover", "minzoom": 10, "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["==", ["get", "class"], "wood"]], "paint": {"fill-color": "#DFE3D2", "fill-opacity": ["interpolate", ["linear"], ["zoom"], 8, 0, 12, 1]}, "layout": {"visibility": "none"}}, {"id": "light-waterway", "type": "line", "source": "openmaptiles", "source-layer": "waterway", "filter": ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], "paint": {"line-color": "#A9C6D3"}, "layout": {"visibility": "none"}}, {"id": "light-building", "type": "fill", "source": "openmaptiles", "source-layer": "building", "minzoom": 12, "paint": {"fill-antialias": true, "fill-color": "#E2DDD0", "fill-outline-color": "#D3CDBE"}, "layout": {"visibility": "none"}}, {"id": "light-tunnel_motorway_casing", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 6, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["==", ["get", "brunnel"], "tunnel"], ["==", ["get", "class"], "motorway"]]], "layout": {"line-cap": "butt", "line-join": "miter", "visibility": "none"}, "paint": {"line-color": "#D3CDBE", "line-opacity": 1, "line-width": ["interpolate", ["exponential", 1.4], ["zoom"], 5.8, 0, 6, 3, 20, 40]}}, {"id": "light-tunnel_motorway_inner", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 6, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["==", ["get", "brunnel"], "tunnel"], ["==", ["get", "class"], "motorway"]]], "layout": {"line-cap": "round", "line-join": "round", "visibility": "none"}, "paint": {"line-color": "rgb(234,234,234)", "line-width": ["interpolate", ["exponential", 1.4], ["zoom"], 4, 2, 6, 1.3, 20, 30]}}, {"id": "light-aeroway-taxiway", "type": "line", "source": "openmaptiles", "source-layer": "aeroway", "minzoom": 12, "filter": ["match", ["get", "class"], ["taxiway"], true, false], "layout": {"line-cap": "round", "line-join": "round", "visibility": "none"}, "paint": {"line-color": "hsl(0,0%,88%)", "line-opacity": 1, "line-width": ["interpolate", ["exponential", 1.55], ["zoom"], 13, 1.8, 20, 20]}}, {"id": "light-aeroway-runway-casing", "type": "line", "source": "openmaptiles", "source-layer": "aeroway", "minzoom": 11, "filter": ["match", ["get", "class"], ["runway"], true, false], "layout": {"line-cap": "round", "line-join": "round", "visibility": "none"}, "paint": {"line-color": "#D3CDBE", "line-opacity": 1, "line-width": ["interpolate", ["exponential", 1.5], ["zoom"], 11, 6, 17, 55]}}, {"id": "light-aeroway-area", "type": "fill", "source": "openmaptiles", "source-layer": "aeroway", "minzoom": 4, "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["match", ["get", "class"], ["runway", "taxiway"], true, false]], "paint": {"fill-color": "rgba(255, 255, 255, 1)", "fill-opacity": ["interpolate", ["linear"], ["zoom"], 13, 0, 14, 1]}, "layout": {"visibility": "none"}}, {"id": "light-aeroway-runway", "type": "line", "source": "openmaptiles", "source-layer": "aeroway", "minzoom": 11, "filter": ["all", ["match", ["get", "class"], ["runway"], true, false], ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false]], "layout": {"line-cap": "round", "line-join": "round", "visibility": "none"}, "paint": {"line-color": "rgba(255, 255, 255, 1)", "line-opacity": 1, "line-width": ["interpolate", ["exponential", 1.5], ["zoom"], 11, 4, 17, 50]}}, {"id": "light-road_area_pier", "type": "fill", "source": "openmaptiles", "source-layer": "transportation", "filter": ["all", ["match", ["geometry-type"], ["MultiPolygon", "Polygon"], true, false], ["==", ["get", "class"], "pier"]], "paint": {"fill-antialias": true, "fill-color": "rgb(242,243,240)"}, "layout": {"visibility": "none"}}, {"id": "light-road_pier", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["match", ["get", "class"], ["pier"], true, false]], "layout": {"line-cap": "round", "line-join": "round", "visibility": "none"}, "paint": {"line-color": "rgb(242,243,240)", "line-width": ["interpolate", ["exponential", 1.2], ["zoom"], 15, 1, 17, 4]}}, {"id": "light-highway_path", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["==", ["get", "class"], "path"]], "layout": {"line-cap": "round", "line-join": "round", "visibility": "none"}, "paint": {"line-color": "#DDD7CA", "line-opacity": 0.9, "line-width": ["interpolate", ["exponential", 1.2], ["zoom"], 13, 1, 20, 10]}}, {"id": "light-highway_minor", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 8, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["match", ["get", "class"], ["minor", "service", "track"], true, false]], "layout": {"line-cap": "round", "line-join": "round", "visibility": "none"}, "paint": {"line-color": "#DDD7CA", "line-opacity": 0.9, "line-width": ["interpolate", ["exponential", 1.55], ["zoom"], 13, 1.8, 20, 20]}}, {"id": "light-highway_major_casing", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 11, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["match", ["get", "class"], ["primary", "secondary", "tertiary", "trunk"], true, false]], "layout": {"line-cap": "butt", "line-join": "miter", "visibility": "none"}, "paint": {"line-color": "#D3CDBE", "line-dasharray": [12, 0], "line-width": ["interpolate", ["exponential", 1.3], ["zoom"], 10, 3, 20, 23]}}, {"id": "light-highway_major_inner", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 11, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["match", ["get", "class"], ["primary", "secondary", "tertiary", "trunk"], true, false]], "layout": {"line-cap": "round", "line-join": "round", "visibility": "none"}, "paint": {"line-color": "#fff", "line-width": ["interpolate", ["exponential", 1.3], ["zoom"], 10, 2, 20, 20]}}, {"id": "light-highway_major_subtle", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "maxzoom": 11, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["match", ["get", "class"], ["primary", "secondary", "tertiary", "trunk"], true, false]], "layout": {"line-cap": "round", "line-join": "round", "visibility": "none"}, "paint": {"line-color": "#DDD7CA", "line-width": 2}}, {"id": "light-highway_motorway_casing", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 6, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["match", ["get", "brunnel"], ["bridge", "tunnel"], false, true], ["==", ["get", "class"], "motorway"]]], "layout": {"line-cap": "butt", "line-join": "miter", "visibility": "none"}, "paint": {"line-color": "#D3CDBE", "line-dasharray": [2, 0], "line-opacity": 1, "line-width": ["interpolate", ["exponential", 1.4], ["zoom"], 5.8, 0, 6, 3, 20, 40]}}, {"id": "light-highway_motorway_inner", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 6, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["match", ["get", "brunnel"], ["bridge", "tunnel"], false, true], ["==", ["get", "class"], "motorway"]]], "layout": {"line-cap": "round", "line-join": "round", "visibility": "none"}, "paint": {"line-color": ["interpolate", ["linear"], ["zoom"], 5.8, "hsla(0,0%,85%,0.53)", 6, "#fff"], "line-width": ["interpolate", ["exponential", 1.4], ["zoom"], 4, 2, 6, 1.3, 20, 30]}}, {"id": "light-highway_motorway_subtle", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "maxzoom": 6, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["==", ["get", "class"], "motorway"]], "layout": {"line-cap": "round", "line-join": "round", "visibility": "none"}, "paint": {"line-color": "#DDD7CA", "line-width": ["interpolate", ["exponential", 1.4], ["zoom"], 4, 2, 6, 1.3]}}, {"id": "light-railway_transit", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 16, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["==", ["get", "class"], "transit"], ["match", ["get", "brunnel"], ["tunnel"], false, true]]], "layout": {"line-join": "round", "visibility": "none"}, "paint": {"line-color": "#dddddd", "line-width": 3}}, {"id": "light-railway_transit_dashline", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 16, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["==", ["get", "class"], "transit"], ["match", ["get", "brunnel"], ["tunnel"], false, true]]], "layout": {"line-join": "round", "visibility": "none"}, "paint": {"line-color": "#fafafa", "line-dasharray": [3, 3], "line-width": 2}}, {"id": "light-railway_service", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 16, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["==", ["get", "class"], "rail"], ["has", "service"]]], "layout": {"line-join": "round", "visibility": "none"}, "paint": {"line-color": "#dddddd", "line-width": 3}}, {"id": "light-railway_service_dashline", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 16, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["==", ["get", "class"], "rail"], ["has", "service"]], "layout": {"line-join": "round", "visibility": "none"}, "paint": {"line-color": "#fafafa", "line-dasharray": [3, 3], "line-width": 2}}, {"id": "light-railway", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 13, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["!", ["has", "service"]], ["==", ["get", "class"], "rail"]]], "layout": {"line-join": "round", "visibility": "none"}, "paint": {"line-color": "#dddddd", "line-width": ["interpolate", ["exponential", 1.3], ["zoom"], 16, 3, 20, 7]}}, {"id": "light-railway_dashline", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 13, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["!", ["has", "service"]], ["==", ["get", "class"], "rail"]]], "layout": {"line-join": "round", "visibility": "none"}, "paint": {"line-color": "#fafafa", "line-dasharray": [3, 3], "line-width": ["interpolate", ["exponential", 1.3], ["zoom"], 16, 2, 20, 6]}}, {"id": "light-highway_motorway_bridge_casing", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 6, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["==", ["get", "brunnel"], "bridge"], ["==", ["get", "class"], "motorway"]]], "layout": {"line-cap": "butt", "line-join": "miter", "visibility": "none"}, "paint": {"line-color": "#D3CDBE", "line-dasharray": [2, 0], "line-opacity": 1, "line-width": ["interpolate", ["exponential", 1.4], ["zoom"], 5.8, 0, 6, 5, 20, 45]}}, {"id": "light-highway_motorway_bridge_inner", "type": "line", "source": "openmaptiles", "source-layer": "transportation", "minzoom": 6, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["all", ["==", ["get", "brunnel"], "bridge"], ["==", ["get", "class"], "motorway"]]], "layout": {"line-cap": "round", "line-join": "round", "visibility": "none"}, "paint": {"line-color": ["interpolate", ["linear"], ["zoom"], 5.8, "hsla(0,0%,85%,0.53)", 6, "#fff"], "line-width": ["interpolate", ["exponential", 1.4], ["zoom"], 4, 2, 6, 1.3, 20, 30]}}, {"id": "light-boundary_3", "type": "line", "source": "openmaptiles", "source-layer": "boundary", "minzoom": 8, "filter": ["all", ["==", ["typeof", ["get", "admin_level"]], "number"], [">=", ["get", "admin_level"], 3], ["<=", ["get", "admin_level"], 6], ["!=", ["get", "maritime"], 1], ["!=", ["get", "disputed"], 1], ["!", ["has", "claimed_by"]]], "paint": {"line-color": "#A79F8F", "line-dasharray": [1, 1], "line-width": ["interpolate", ["linear", 1], ["zoom"], 7, 1, 11, 2]}, "layout": {"visibility": "none"}}, {"id": "light-boundary_2", "type": "line", "source": "openmaptiles", "source-layer": "boundary", "filter": ["all", ["==", ["get", "admin_level"], 2], ["!=", ["get", "maritime"], 1], ["!=", ["get", "disputed"], 1], ["!", ["has", "claimed_by"]]], "layout": {"line-cap": "round", "line-join": "round", "visibility": "none"}, "paint": {"line-color": "#A79F8F", "line-opacity": ["interpolate", ["linear"], ["zoom"], 0, 0.4, 4, 1], "line-width": ["interpolate", ["linear"], ["zoom"], 3, 1, 5, 1.2, 12, 3]}}, {"id": "light-boundary_disputed", "type": "line", "source": "openmaptiles", "source-layer": "boundary", "filter": ["all", ["!=", ["get", "maritime"], 1], ["==", ["get", "disputed"], 1]], "paint": {"line-color": "hsl(0,0%,70%)", "line-dasharray": [1, 2], "line-width": ["interpolate", ["linear"], ["zoom"], 3, 1, 5, 1.2, 12, 3]}, "layout": {"visibility": "none"}}, {"id": "light-waterway_line_label", "type": "symbol", "source": "openmaptiles", "source-layer": "waterway", "minzoom": 10, "filter": ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], "layout": {"symbol-placement": "line", "symbol-spacing": 350, "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], " ", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Italic"], "text-letter-spacing": 0.2, "text-max-width": 5, "text-size": 14, "visibility": "none"}, "paint": {"text-color": "#4F7F96", "text-halo-color": "#F6F4EF", "text-halo-width": 1.5}}, {"id": "light-water_name_point_label", "type": "symbol", "source": "openmaptiles", "source-layer": "water_name", "filter": ["match", ["geometry-type"], ["MultiPoint", "Point"], true, false], "layout": {"text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Italic"], "text-letter-spacing": 0.2, "text-max-width": 5, "text-size": ["interpolate", ["linear"], ["zoom"], 0, 10, 8, 14], "visibility": "none"}, "paint": {"text-color": "#4F7F96", "text-halo-color": "#F6F4EF", "text-halo-width": 1.5}}, {"id": "light-water_name_line_label", "type": "symbol", "source": "openmaptiles", "source-layer": "water_name", "filter": ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], "layout": {"symbol-placement": "line", "symbol-spacing": 350, "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], " ", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Italic"], "text-letter-spacing": 0.2, "text-max-width": 5, "text-size": 14, "visibility": "none"}, "paint": {"text-color": "#4F7F96", "text-halo-color": "#F6F4EF", "text-halo-width": 1.5}}, {"id": "light-highway-name-path", "type": "symbol", "source": "openmaptiles", "source-layer": "transportation_name", "minzoom": 15.5, "filter": ["==", ["get", "class"], "path"], "layout": {"symbol-placement": "line", "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], " ", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-rotation-alignment": "map", "text-size": ["interpolate", ["linear"], ["zoom"], 13, 12, 14, 13], "visibility": "none"}, "paint": {"text-color": "#576169", "text-halo-color": "#F6F4EF", "text-halo-width": 0.5}}, {"id": "light-highway-name-minor", "type": "symbol", "source": "openmaptiles", "source-layer": "transportation_name", "minzoom": 15, "filter": ["all", ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false], ["match", ["get", "class"], ["minor", "service", "track"], true, false]], "layout": {"symbol-placement": "line", "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], " ", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-rotation-alignment": "map", "text-size": ["interpolate", ["linear"], ["zoom"], 13, 12, 14, 13], "visibility": "none"}, "paint": {"text-color": "#576169", "text-halo-blur": 0.5, "text-halo-width": 1, "text-halo-color": "#F6F4EF"}}, {"id": "light-highway-name-major", "type": "symbol", "source": "openmaptiles", "source-layer": "transportation_name", "minzoom": 12.2, "filter": ["match", ["get", "class"], ["primary", "secondary", "tertiary", "trunk"], true, false], "layout": {"symbol-placement": "line", "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], " ", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-rotation-alignment": "map", "text-size": ["interpolate", ["linear"], ["zoom"], 13, 12, 14, 13], "visibility": "none"}, "paint": {"text-color": "#576169", "text-halo-blur": 0.5, "text-halo-width": 1, "text-halo-color": "#F6F4EF"}}, {"id": "light-airport", "type": "symbol", "source": "openmaptiles", "source-layer": "aerodrome_label", "minzoom": 11, "filter": ["all", ["has", "iata"]], "layout": {"icon-image": "airport_11", "icon-size": 1, "text-anchor": "top", "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-max-width": 9, "text-offset": [0, 0.6], "text-optional": true, "text-padding": 2, "text-size": 12, "visibility": "none"}, "paint": {"text-color": "#576169", "text-halo-blur": 0.5, "text-halo-color": "#F6F4EF", "text-halo-width": 1}}, {"id": "light-label_other", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "minzoom": 8, "filter": ["match", ["get", "class"], ["city", "continent", "country", "state", "town", "village"], false, true], "layout": {"text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Italic"], "text-letter-spacing": 0.1, "text-max-width": 9, "text-size": ["interpolate", ["linear"], ["zoom"], 8, 9, 12, 10], "text-transform": "uppercase", "visibility": "none"}, "paint": {"text-color": "#576169", "text-halo-blur": 1, "text-halo-color": "#F6F4EF", "text-halo-width": 1}}, {"id": "light-label_village", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "minzoom": 9, "filter": ["==", ["get", "class"], "village"], "layout": {"icon-allow-overlap": true, "icon-image": ["step", ["zoom"], "circle_11_black", 10, ""], "icon-optional": false, "icon-size": 0.2, "text-anchor": "bottom", "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-max-width": 8, "text-size": ["interpolate", ["exponential", 1.2], ["zoom"], 7, 10, 11, 12], "visibility": "none"}, "paint": {"text-color": "#576169", "text-halo-blur": 1, "text-halo-color": "#F6F4EF", "text-halo-width": 1}}, {"id": "light-label_town", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "minzoom": 6, "filter": ["==", ["get", "class"], "town"], "layout": {"icon-allow-overlap": true, "icon-image": ["step", ["zoom"], "circle_11_black", 10, ""], "icon-optional": false, "icon-size": 0.2, "text-anchor": "bottom", "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-max-width": 8, "text-size": ["interpolate", ["exponential", 1.2], ["zoom"], 7, 12, 11, 14], "visibility": "none"}, "paint": {"text-color": "#576169", "text-halo-blur": 1, "text-halo-color": "#F6F4EF", "text-halo-width": 1}}, {"id": "light-label_state", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "minzoom": 5, "maxzoom": 8, "filter": ["==", ["get", "class"], "state"], "layout": {"text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Italic"], "text-letter-spacing": 0.2, "text-max-width": 9, "text-size": ["interpolate", ["linear"], ["zoom"], 5, 10, 8, 14], "text-transform": "uppercase", "visibility": "none"}, "paint": {"text-color": "#576169", "text-halo-blur": 1, "text-halo-color": "#F6F4EF", "text-halo-width": 1}}, {"id": "light-label_city", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "minzoom": 3, "filter": ["all", ["==", ["get", "class"], "city"], ["!=", ["get", "capital"], 2]], "layout": {"icon-allow-overlap": true, "icon-image": ["step", ["zoom"], "circle_11_black", 9, ""], "icon-optional": false, "icon-size": 0.4, "text-anchor": "bottom", "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Regular"], "text-max-width": 8, "text-offset": [0, -0.1], "text-size": ["interpolate", ["exponential", 1.2], ["zoom"], 4, 11, 7, 13, 11, 18], "visibility": "none"}, "paint": {"text-color": "#576169", "text-halo-blur": 1, "text-halo-color": "#F6F4EF", "text-halo-width": 1}}, {"id": "light-label_city_capital", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "minzoom": 3, "filter": ["all", ["==", ["get", "class"], "city"], ["==", ["get", "capital"], 2]], "layout": {"icon-allow-overlap": true, "icon-image": ["step", ["zoom"], "circle_11_black", 9, ""], "icon-optional": false, "icon-size": 0.5, "text-anchor": "bottom", "text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Bold"], "text-max-width": 8, "text-offset": [0, -0.2], "text-size": ["interpolate", ["exponential", 1.2], ["zoom"], 4, 12, 7, 14, 11, 20], "visibility": "none"}, "paint": {"text-color": "#576169", "text-halo-blur": 1, "text-halo-color": "#F6F4EF", "text-halo-width": 1}}, {"id": "light-label_country_3", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "minzoom": 2, "maxzoom": 9, "filter": ["all", ["==", ["get", "class"], "country"], [">=", ["get", "rank"], 3]], "layout": {"text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Bold"], "text-max-width": 6.25, "text-size": ["interpolate", ["linear"], ["zoom"], 3, 9, 7, 17], "visibility": "none"}, "paint": {"text-color": "#576169", "text-halo-blur": 1, "text-halo-color": "#F6F4EF", "text-halo-width": 1}}, {"id": "light-label_country_2", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "maxzoom": 9, "filter": ["all", ["==", ["get", "class"], "country"], ["==", ["get", "rank"], 2]], "layout": {"text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Bold"], "text-max-width": 6.25, "text-size": ["interpolate", ["linear"], ["zoom"], 2, 9, 5, 17], "visibility": "none"}, "paint": {"text-color": "#576169", "text-halo-blur": 1, "text-halo-color": "#F6F4EF", "text-halo-width": 1}}, {"id": "light-label_country_1", "type": "symbol", "source": "openmaptiles", "source-layer": "place", "maxzoom": 9, "filter": ["all", ["==", ["get", "class"], "country"], ["==", ["get", "rank"], 1]], "layout": {"text-field": ["case", ["has", "name:nonlatin"], ["concat", ["get", "name:latin"], "\n", ["get", "name:nonlatin"]], ["coalesce", ["get", "name_en"], ["get", "name"]]], "text-font": ["Noto Sans Bold"], "text-max-width": 6.25, "text-size": ["interpolate", ["linear"], ["zoom"], 1, 9, 4, 17], "visibility": "none"}, "paint": {"text-color": "#576169", "text-halo-blur": 1, "text-halo-color": "#F6F4EF", "text-halo-width": 1}}];
OH2O._LIGHT_LAYER_IDS = ["light-background", "light-park", "light-water", "light-landcover_ice_shelf", "light-landcover_glacier", "light-landuse_residential", "light-landcover_wood", "light-waterway", "light-building", "light-tunnel_motorway_casing", "light-tunnel_motorway_inner", "light-aeroway-taxiway", "light-aeroway-runway-casing", "light-aeroway-area", "light-aeroway-runway", "light-road_area_pier", "light-road_pier", "light-highway_path", "light-highway_minor", "light-highway_major_casing", "light-highway_major_inner", "light-highway_major_subtle", "light-highway_motorway_casing", "light-highway_motorway_inner", "light-highway_motorway_subtle", "light-railway_transit", "light-railway_transit_dashline", "light-railway_service", "light-railway_service_dashline", "light-railway", "light-railway_dashline", "light-highway_motorway_bridge_casing", "light-highway_motorway_bridge_inner", "light-boundary_3", "light-boundary_2", "light-boundary_disputed", "light-waterway_line_label", "light-water_name_point_label", "light-water_name_line_label", "light-highway-name-path", "light-highway-name-minor", "light-highway-name-major", "light-airport", "light-label_other", "light-label_village", "light-label_town", "light-label_state", "light-label_city", "light-label_city_capital", "light-label_country_3", "light-label_country_2", "light-label_country_1"];

OH2O._AERIAL_SOURCES = {
    'esri-aerial': {
        type: 'raster',
        tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'],
        tileSize: 256, maxzoom: 19,
        attribution: '&copy; Esri, Maxar, Earthstar Geographics'
    },
    'esri-labels': {
        type: 'raster',
        tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}'],
        tileSize: 256, maxzoom: 19
    }
};

/* ── Which base map shows ─────────────────────────────────────────────────
   Two buttons on every map: Map and Aerial. Aerial is the Esri photo. Map is a
   vector base that follows the page's theme: the light one (Positron in the
   light theme's paper colours) when <html data-theme> is light, the dark one
   otherwise. Both vector styles are baked into every map's style and only the
   visible one draws, so a switch, or a change of theme while a map is open, is a
   visibility flip: no reload, no camera move. A map opens on Aerial. */
OH2O.theme = function () {
    return document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
};
/* The ground each vector style draws on. The dark one is the dark theme's field colour. */
OH2O._GROUND = { dark: '#0A0F14', light: '#EFECE4' };
OH2O._maps = [];

/* Build a complete MapLibre style with BOTH vector basemaps and the aerial baked in;
   the inactive ones are just hidden. mode is 'aerial' (the default) or 'map'. */
OH2O.basemapStyle = function (mode) {
    OH2O._patchMapClass();
    mode = mode === 'map' || mode === 'dark' ? 'map' : 'aerial';
    var mapShows = mode === 'map', theme = OH2O.theme();
    var sources = {};
    Object.keys(OH2O._DARK_SOURCES).forEach(function (k) { sources[k] = OH2O._DARK_SOURCES[k]; });
    Object.keys(OH2O._AERIAL_SOURCES).forEach(function (k) { sources[k] = OH2O._AERIAL_SOURCES[k]; });

    var layers = [];
    OH2O._DARK_LAYERS.forEach(function (L) {
        var c = JSON.parse(JSON.stringify(L));
        c.layout = c.layout || {};
        c.layout.visibility = c.id === 'background' || (mapShows && theme === 'dark') ? 'visible' : 'none';
        if (c.id === 'background') {
            c.paint = c.paint || {};
            c.paint['background-color'] = OH2O._GROUND.dark;
        }
        layers.push(c);
    });
    OH2O._LIGHT_LAYERS.forEach(function (L) {
        var c = JSON.parse(JSON.stringify(L));
        c.layout = c.layout || {};
        c.layout.visibility = mapShows && theme === 'light' ? 'visible' : 'none';
        layers.push(c);
    });
    layers.push({ id: 'aerial-tiles', type: 'raster', source: 'esri-aerial',
        layout: { visibility: mapShows ? 'none' : 'visible' } });
    layers.push({ id: 'aerial-labels', type: 'raster', source: 'esri-labels',
        layout: { visibility: mapShows ? 'none' : 'visible' }, paint: { 'raster-opacity': 0.7 } });

    return {
        version: 8, name: 'OpenH2O',
        glyphs: OH2O.GLYPHS, sprite: OH2O.SPRITE,
        sources: sources, layers: layers
    };
};

/* Put a map's base layers in line with its mode and the page's theme. */
/* PREVIEW: a name is placed after the marks, so it steps aside from every mark instead of
   printing across one. MapLibre places the top layer first, so each name layer above the
   lowest mark layer moves just under it. */
OH2O._labelsUnderMarks = function (map) {
    if (!OH2O.symbologyPreview || !map.getStyle()) return;
    var layers = map.getStyle().layers, first = null, below = false;
    layers.forEach(function (l) {
        var img = l.layout && l.layout['icon-image'];
        if (!first && l.type === 'symbol' && img && JSON.stringify(img).indexOf('mark-') >= 0) first = l.id;
    });
    if (!first) return;
    layers.forEach(function (l) {
        if (l.id === first) { below = true; return; }
        if (below && l.type === 'symbol' && l.layout && l.layout['text-field'] && !l.layout['icon-image']) {
            map.moveLayer(l.id, first);
            // Clear of its own mark's box, which now blocks it like any other mark.
            if (l.layout['text-radial-offset'] != null) map.setLayoutProperty(l.id, 'text-radial-offset', 1.6);
            else if (Array.isArray(l.layout['text-offset']) && l.layout['text-offset'][1] > 0) map.setLayoutProperty(l.id, 'text-offset', [0, 1.6]);
        }
    });
};
OH2O._applyBase = function (map) {
    // A map's style loads a moment after the map is made: apply when it has.
    if (!map.getLayer('aerial-tiles')) { map.once('load', function () { OH2O._applyBase(map); }); return; }
    var mapShows = map.__oh2oMode === 'map', theme = OH2O.theme();
    function show(id, on) {
        if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none');
    }
    OH2O._DARK_LAYER_IDS.forEach(function (id) { show(id, mapShows && theme === 'dark'); });
    OH2O._LIGHT_LAYER_IDS.forEach(function (id) { show(id, mapShows && theme === 'light'); });
    show('aerial-tiles', !mapShows);
    // PREVIEW: over the photo, the place names come from the vector tiles, not the picture of
    // them, so they give way to the site's own marks and names instead of printing under them.
    var vectorPlaces = OH2O.symbologyPreview ? ['place_village', 'place_town', 'place_city', 'place_city_large'] : [];
    show('aerial-labels', !mapShows && !vectorPlaces.length);
    if (!mapShows) vectorPlaces.forEach(function (id) { show(id, true); });
    OH2O._labelsUnderMarks(map);
    map.once('idle', function () { OH2O._labelsUnderMarks(map); });
    map.__oh2oTheme = theme;
    // The palette follows the background: the light one only over the light map.
    var palette = mapShows && theme === 'light' ? 'light' : 'dark';
    if (map.__oh2oPalette !== palette) OH2O._repaint(map, palette);
    OH2O._setBaseAttr(map, palette);
    (map.__oh2oFns || []).forEach(function (fn) { fn(palette); });
};

/* Flip basemap by toggling layer visibility. mode is 'aerial' or 'map'; returns it. */
OH2O.switchBasemap = function (map, mode) {
    OH2O._patchMapClass();
    mode = mode === 'map' || mode === 'dark' ? 'map' : 'aerial';
    map.__oh2oMode = mode;
    if (OH2O._maps.indexOf(map) < 0) OH2O._maps.push(map);
    OH2O._applyBase(map);
    return mode;
};

/* One watcher on the html element: a change of theme re-applies every open map's base. */
new MutationObserver(function () {
    OH2O._maps.forEach(function (map) {
        if (map.__oh2oTheme !== OH2O.theme()) OH2O._applyBase(map);
    });
}).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

/* Inject a compact Map/Aerial basemap toggle into a map's own container.
   Used by detail mini-maps so every map shares one toggle implementation. */
var _ICON_MAP = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6"/></svg>';
var _ICON_AERIAL = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>';

OH2O.mountBasemapToggle = function (map, mode) {
    mode = mode === 'map' || mode === 'dark' ? 'map' : 'aerial';
    var host = map.getContainer();
    if (getComputedStyle(host).position === 'static') host.style.position = 'relative';
    var bar = document.createElement('div');
    // A flex row, so a second group (OH2O.mountOpenETFieldsToggle) sits beside this one.
    bar.style.cssText = 'position:absolute;top:10px;left:10px;z-index:5;display:flex;gap:8px;';
    var group = document.createElement('div');
    group.className = 'tb-group';
    var bMap = document.createElement('button');
    bMap.className = 'tb-btn' + (mode === 'map' ? ' active' : '');
    bMap.type = 'button'; bMap.innerHTML = _ICON_MAP + ' Map';
    var bAerial = document.createElement('button');
    bAerial.className = 'tb-btn' + (mode === 'aerial' ? ' active' : '');
    bAerial.type = 'button'; bAerial.innerHTML = _ICON_AERIAL + ' Aerial';
    group.appendChild(bMap); group.appendChild(bAerial);
    bar.appendChild(group); host.appendChild(bar);
    OH2O.switchBasemap(map, mode);
    bMap.addEventListener('click', function () {
        OH2O.switchBasemap(map, 'map'); bMap.classList.add('active'); bAerial.classList.remove('active');
    });
    bAerial.addEventListener('click', function () {
        OH2O.switchBasemap(map, 'aerial'); bAerial.classList.add('active'); bMap.classList.remove('active');
    });
    return bar;
};

/* ── OpenET's fields on a detail map, off until a person ticks the box ──
   The outlines show only when asked for, and OpenET is named on the map
   whenever they show. Adds a second group to the map's Map/Aerial bar holding one
   checkbox ("OpenET fields", with a dashed swatch), a dashed line layer, and a credit
   chip at the map's bottom-left. The box is unticked on every call: nothing is
   remembered between pages or panes. Called again on the same map (a pane swapped in
   place), it takes the new outlines, or hides the group when there are none. No fill
   (it would hide the use area's own fill and label) and no label per field. */
OH2O.mountOpenETFieldsToggle = function (map, fc) {
    var has = !!(fc && fc.features && fc.features.length);
    var state = map.__openetFields;
    if (!state) {
        if (!has) return null;
        var host = map.getContainer();
        var first = host.querySelector('.tb-group');
        if (!first) return null;
        var bar = first.parentElement;
        var group = document.createElement('div');
        group.className = 'tb-group';
        var label = document.createElement('label');
        label.className = 'tb-btn layer-toggle';
        var box = document.createElement('input');
        box.type = 'checkbox';
        box.checked = false;
        var swatch = document.createElement('span');
        swatch.className = 'layer-swatch-dashed';
        swatch.style.borderTopColor = OH2O.tokenize(OH2O.colors.openet);
        var name = document.createElement('span');
        name.textContent = 'OpenET fields';
        label.appendChild(box); label.appendChild(swatch); label.appendChild(name);
        group.appendChild(label);
        bar.appendChild(group);
        var credit = document.createElement('div');
        credit.className = 'map-credit-chip';
        credit.textContent = 'OpenET field outlines';
        host.appendChild(credit);
        map.addSource('openet-fields', { type: 'geojson', data: fc });
        map.addLayer({
            id: 'openet-fields-outline', type: 'line', source: 'openet-fields',
            layout: { visibility: 'none' },
            paint: { 'line-color': OH2O.colors.openet, 'line-width': 2, 'line-dasharray': [2, 1.5] }
        }, map.getLayer('parcel-label') ? 'parcel-label' : undefined);
        state = map.__openetFields = {
            group: group,
            set: function (on) {
                box.checked = on;
                map.setLayoutProperty('openet-fields-outline', 'visibility', on ? 'visible' : 'none');
                credit.hidden = !on;
            }
        };
        box.addEventListener('change', function () { state.set(box.checked); });
    } else if (has) {
        map.getSource('openet-fields').setData(fc);
    }
    state.group.hidden = !has;
    state.set(false);
    return state.group;
};

/* ── Frame a map on the agency boundary ───────────────────────────
   The two draw-your-boundary maps (zone_create, infrastructure add) used to
   open on a fixed point in the mountains with no sense of where the agency
   actually is. Fetches `geography:boundaries_geojson`; with features, draws
   an outline + an always-on centered label and fits the map to it; with none
   (a deployment that has not drawn its boundary yet) leaves the map's own
   center/zoom alone — there is nothing to frame on.

   Returns the fetch promise (never rejects) so a caller adds its OWN layers
   inside `.then()`, which guarantees they are added to the map AFTER this
   helper's, whichever way the fetch resolves — layer order is add order, not
   call order, and the fetch is async, so calling this first in the source
   only draws the caller's layers on top if the caller also waits on it. */
OH2O.frameOnBoundary = function (map, url) {
    return fetch(url)
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (fc) {
            if (!fc || !fc.features || !fc.features.length) return;
            map.addSource('boundary', { type: 'geojson', data: fc });
            // The frame, as the Map page draws it: a light line over a dark casing.
            map.addLayer({
                id: 'boundary-casing', type: 'line', source: 'boundary',
                paint: { 'line-color': OH2O.colors.frameCasing, 'line-width': 5, 'line-opacity': 0.55 }
            });
            map.addLayer({
                id: 'boundary-outline', type: 'line', source: 'boundary',
                paint: { 'line-color': OH2O.colors.frame, 'line-width': 2, 'line-opacity': 0.95 }
            });
            // One label per boundary, not one per polygon part: a two-part
            // MultiPolygon labelled from the polygon source paints its name
            // twice (seen on the add page). Label a point
            // source built from each feature's bbox centre instead.
            var pts = { type: 'FeatureCollection', features: fc.features.map(function (f) {
                var b = OH2O._geojsonBounds({ type: 'FeatureCollection', features: [f] });
                return { type: 'Feature', properties: f.properties || {},
                         geometry: { type: 'Point', coordinates: b ? [(b[0][0] + b[1][0]) / 2, (b[0][1] + b[1][1]) / 2] : [0, 0] } };
            }) };
            map.addSource('boundary-label-points', { type: 'geojson', data: pts });
            OH2O.addDetailLabel(map, 'boundary-label-points', 'boundary', { id: 'boundary-label', anchor: 'center' });
            var bounds = OH2O._geojsonBounds(fc);
            if (bounds) map.fitBounds(bounds, { padding: 40 });
        })
        .catch(function () { /* keep the map's initial center/zoom */ });
};

/* ── Persistent detail-pane map (master-detail workspace engine) ────────────
   The shared spine of the v2.0 master-detail screens. The map element lives in
   the pane SHELL (the workspace layout / the standalone detail page); each
   swapped-in detail body calls OH2O.detailPaneMap() to re-point that ONE map at
   the newly selected feature. The map is built once per host and thereafter only
   setData + reframed — never torn down and rebuilt — which is what kills the
   tile-load flash on row-to-row switching. Handles both point geometries (wells,
   diversions, stations: glow + marker) and polygon geometries (parcels, zones,
   recharge: fill + outline), auto-detected from the GeoJSON. */

OH2O._detailMaps = OH2O._detailMaps || {};

/* Walk arbitrarily-nested GeoJSON coordinates down to [lon,lat] pairs. */
OH2O._walkCoords = function (geo, cb) {
    if (!geo) return;
    if (typeof geo[0] === 'number' && typeof geo[1] === 'number') { cb(geo); return; }
    for (var i = 0; i < geo.length; i++) OH2O._walkCoords(geo[i], cb);
};

/* Bounding box [[minLon,minLat],[maxLon,maxLat]] of a FeatureCollection, or null. */
OH2O._geojsonBounds = function (gj) {
    var pts = [];
    (gj.features || []).forEach(function (f) {
        if (f.geometry && f.geometry.coordinates) {
            OH2O._walkCoords(f.geometry.coordinates, function (pt) { pts.push(pt); });
        }
    });
    if (!pts.length) return null;
    var lons = pts.map(function (c) { return c[0]; });
    var lats = pts.map(function (c) { return c[1]; });
    return [[Math.min.apply(null, lons), Math.min.apply(null, lats)],
            [Math.max.apply(null, lons), Math.max.apply(null, lats)]];
};

OH2O._geojsonIsPoint = function (gj) {
    var f = (gj.features || [])[0];
    return !!(f && f.geometry && /Point/.test(f.geometry.type || ''));
};

/* Frame a map on a bounding box. A single point gives a degenerate box, so fall
   back to center + fixed zoom; anything with real extent uses fitBounds. */
OH2O._frameBounds = function (map, bounds) {
    var spanLon = bounds[1][0] - bounds[0][0];
    var spanLat = bounds[1][1] - bounds[0][1];
    if (spanLon < 1e-6 && spanLat < 1e-6) {
        map.easeTo({ center: [bounds[0][0], bounds[0][1]], zoom: 14, duration: 0 });
    } else {
        map.fitBounds(bounds, { padding: 40, maxZoom: 16, duration: 0 });
    }
};

/* Add this feature's layers (point or polygon) to a freshly-loaded map. opts:
     labelAt   'point_on_surface' reads a server-supplied `label_point`
               ([lng, lat]) off each feature's properties and labels a
               separate one-point-per-feature source instead of the polygon
               source itself: a MultiPolygon with many disjoint parts
               (a GSA union of scattered parcels, or a zone) otherwise stamps
               a symbol layer placed ON the polygon source once PER PART —
               the same fault `zone_labels_geojson` already fixed for the
               full map. Falls back to labeling the polygon source directly
               (today's behavior) when no feature carries `label_point` (an
               older cached response, or a caller that never asked for this).
     geojson   the FeatureCollection just loaded into `src`, read for the
               `label_point` properties above; ignored when isPoint. */
/* A detail map's one mark is sized for its band, not the overview's zoom ramp:
   the detail map frames a single point at zoom 14, and a mark drawn at the
   ramp's size sat as "a tiny dot" in a 1,430 x 380 band. Here the mark is
   2 x DETAIL_POINT_RADIUS (18 px) across at every zoom, whatever its kind. */
OH2O.DETAIL_POINT_RADIUS = 9;

OH2O._addDetailLayers = function (map, src, key, isPoint, popup, opts) {
    opts = opts || {};
    if (isPoint) {
        var mark = OH2O.marks[key] ? key : 'well';
        OH2O.addMarkLayer(map, src + '-point', src, mark,
            { size: (2 * OH2O.DETAIL_POINT_RADIUS) / OH2O.marks[mark].size });
        OH2O.addDetailLabel(map, src, key, { id: src + '-label', offset: [0, 1.3] });
        if (popup) OH2O.attachPopup(map, src + '-point', popup);
    } else {
        OH2O.addAreaLayers(map, src, src, key);
        var labelSrc = src;
        if (opts.labelAt === 'point_on_surface' && opts.geojson) {
            var pts = (opts.geojson.features || [])
                .filter(function (f) { return f.properties && f.properties.label_point; })
                .map(function (f) {
                    return { type: 'Feature',
                        geometry: { type: 'Point', coordinates: f.properties.label_point },
                        properties: f.properties };
                });
            if (pts.length) {
                labelSrc = src + '-label-point';
                map.addSource(labelSrc, { type: 'geojson', data: { type: 'FeatureCollection', features: pts } });
            }
        }
        OH2O.addDetailLabel(map, labelSrc, key, { id: src + '-label', anchor: 'center', offset: [0, 0] });
        if (popup) OH2O.attachPopup(map, src + '-fill', popup);
    }
};

/* Public entry point. opts:
     card   id of the wrapping card element (shown/hidden by geometry presence)
     host   id of the map container element
     dataEl id of the json_script element carrying this feature's GeoJSON
     source MapLibre source name + layer-id prefix (e.g. 'well', 'parcel')
     key    OH2O.entities key for color/label rules (defaults to source)
     popup  optional fn(properties) -> popup HTML
     onMapLoad optional fn(map) -> run ONCE, after the feature's own layers are
            added on first build, for a per-screen substrate (e.g. the POD pane
            drops the river/canal flowlines beneath the diversion point). Does
            NOT re-run on row-to-row swaps — the substrate is built once with the
            map, same as the basemap.
     labelAt   optional, forwarded to OH2O._addDetailLayers: pass
            'point_on_surface' for a polygon feature whose geojson carries a
            `label_point` per feature, so a multi-part MultiPolygon gets one
            label instead of one per part.
   Defensive: polls until maplibre + the toolkit are ready, no-ops when the page
   has no map host, hides the card when the feature has no geometry. */
OH2O.detailPaneMap = function (opts) {
    var src = opts.source;
    var key = opts.key || opts.source;
    function boot() {
        if (typeof maplibregl === 'undefined' || !window.OH2O || !OH2O.basemapStyle) {
            return window.setTimeout(boot, 50);
        }
        var card = document.getElementById(opts.card);
        var host = document.getElementById(opts.host);
        var dataEl = document.getElementById(opts.dataEl);
        if (!host) return;                                   // page has no map host
        if (!dataEl) { if (card) card.style.display = 'none'; return; }  // no geometry
        if (card) card.style.display = '';

        var geojson = JSON.parse(dataEl.textContent);
        var bounds = OH2O._geojsonBounds(geojson);
        var isPoint = OH2O._geojsonIsPoint(geojson);
        var center = bounds
            ? [(bounds[0][0] + bounds[1][0]) / 2, (bounds[0][1] + bounds[1][1]) / 2]
            : [-120.5, 37.3];

        var reg = OH2O._detailMaps[opts.host];
        var map = reg && reg.map;
        if (map && map.__oh2oReady) {
            // UPDATE in place — no rebuild, no flash.
            map.getSource(src).setData(geojson);
            map.resize();                        // card may have been display:none
            if (bounds) OH2O._frameBounds(map, bounds);
            return;
        }
        if (map) return;                         // a map is mid-build; its load handler honours latest data

        // CREATE once.
        map = new maplibregl.Map({
            cooperativeGestures: true,  // plain scroll passes to the page; Cmd/Ctrl+scroll zooms
            container: opts.host, style: OH2O.basemapStyle('aerial'),
            center: center, zoom: 13, fadeDuration: 0
        });
        OH2O._detailMaps[opts.host] = { map: map };
        map.on('load', function () {
            map.addControl(new maplibregl.NavigationControl(), 'bottom-right');
            OH2O.mountBasemapToggle(map, 'aerial');
            map.addSource(src, { type: 'geojson', data: geojson });
            OH2O._addDetailLayers(map, src, key, isPoint, opts.popup,
                { labelAt: opts.labelAt, geojson: geojson });
            // Per-screen substrate (e.g. POD flowlines), added once beneath the
            // feature's own layers. Guarded so a screen's substrate fetch can't
            // abort the map build.
            if (opts.onMapLoad) { try { opts.onMapLoad(map); } catch (e) { /* substrate optional */ } }
            // Honour the CURRENT selection — the user may have switched while the
            // tiles were still loading.
            var latest = document.getElementById(opts.dataEl);
            if (latest) {
                try {
                    var gj = JSON.parse(latest.textContent);
                    map.getSource(src).setData(gj);
                    var b = OH2O._geojsonBounds(gj);
                    if (b) OH2O._frameBounds(map, b);
                } catch (e) { /* keep initial frame */ }
            } else if (bounds) {
                OH2O._frameBounds(map, bounds);
            }
            map.__oh2oReady = true;
        });
    }
    boot();
};

})();

/* ── Crop ET across the whole area, on the Map page ──
   Every OpenET field inside the site's boundary, filled by crop ET depth in inches for the
   month (or water year to date) chosen in the legend, on the ramp and fixed breaks set
   above (OH2O.cropET: a month's breaks for a month, a water year's for a water year); a
   field with no figure is filled the no-figure grey. Off until its Layers-panel box is
   ticked: the outlines (about 0.9 MB gzip for 9,000 fields) load only then, and a new
   choice fetches only the depths, joined to the outlines by field number through
   feature state. */
Object.assign(OH2O.cropET, {
    _has: ['==', ['typeof', ['feature-state', 'd']], 'number'],
    fillPaint: function (breaks) {
        var b = (breaks || OH2O.cropET.BREAKS.month).slice(1), R = OH2O.cropET.RAMP;
        return {
            'fill-color': ['case', OH2O.cropET._has,
                ['step', ['feature-state', 'd'], R[0], b[0], R[1], b[1], R[2], b[2], R[3], b[3], R[4]],
                OH2O.cropET.NO_FIGURE],
            'fill-opacity': ['case', OH2O.cropET._has, 0.9, 0.4]
        };
    },
    swatchStyle: function () {
        return 'display:inline-block;width:14px;height:14px;border-radius:2px;flex:none;' +
            'background:linear-gradient(90deg,' + OH2O.cropET.RAMP.join(',') + ')';  // read through OH2O.tokenize by the key
    }
});

OH2O.mountCropETLayer = function (map, cfg) {
    var C = OH2O.cropET, W = cfg.words;
    var box = document.querySelector('#controls input[data-layers*="openet-area-fill"]');
    var legend = document.getElementById('legend');
    if (!box || !legend || !cfg.choices.length) return;
    var badge = box.parentElement.querySelector('.layer-count');

    var block = document.createElement('div');
    block.className = 'legend-crop-et';
    block.hidden = true;
    var h4 = document.createElement('h4');
    h4.textContent = W.title;
    var select = document.createElement('select');
    select.className = 'legend-select';
    select.setAttribute('aria-label', W.chooser);
    var groups = {};
    cfg.choices.forEach(function (c, i) {
        var g = groups[c.group];
        if (!g) { g = groups[c.group] = document.createElement('optgroup'); g.label = c.group; select.appendChild(g); }
        var o = document.createElement('option'); o.value = String(i); o.textContent = c.label; g.appendChild(o);
    });
    var rows = document.createElement('div');
    var empty = document.createElement('p');
    empty.className = 'legend-note'; empty.hidden = true;
    // Under the ramp: which way it runs, then the no-figure grey with its own swatch.
    var direction = document.createElement('p');
    direction.className = 'legend-note'; direction.textContent = W.darker;
    var noFigure = document.createElement('div');
    noFigure.className = 'legend-row legend-no-figure';
    var grey = document.createElement('span');
    grey.className = 'swatch-fill'; grey.style.background = OH2O.tokenize(C.NO_FIGURE); grey.style.opacity = '0.55';
    noFigure.appendChild(grey); noFigure.appendChild(document.createTextNode(W.noFigure));
    var credit = document.createElement('p');
    credit.className = 'legend-note';
    credit.appendChild(document.createTextNode(W.sourceBefore));
    var link = document.createElement('a');
    link.href = 'https://etdata.org'; link.target = '_blank'; link.rel = 'noopener'; link.textContent = 'OpenET';
    credit.appendChild(link);
    [h4, select, rows, direction, noFigure, empty, credit].forEach(function (el) { block.appendChild(el); });
    legend.insertBefore(block, legend.firstChild);
    var others = legend.querySelector('h4:not(.legend-crop-et h4)');

    // The ramp and its limits do not change with the choice's figures, only with its kind.
    function ramp(breaks) {
        rows.innerHTML = '';
        var bar = document.createElement('div'); bar.className = 'legend-ramp';
        C.RAMP.forEach(function (color) {
            var cell = document.createElement('span'); cell.style.background = color; bar.appendChild(cell);
        });
        var ticks = document.createElement('div'); ticks.className = 'legend-ramp-ticks';
        breaks.forEach(function (v) {
            var t = document.createElement('span'); t.textContent = String(v); ticks.appendChild(t);
        });
        rows.appendChild(bar); rows.appendChild(ticks);
    }

    var loaded = false, depths = {}, breaks = C.BREAKS.month;
    function fmt(n) { return (Math.round(n * 100) / 100).toString(); }
    // On the light map the palest class is nearly the paper's own color: its fields take the
    // no-figure grey as a hairline outline. Elsewhere every field keeps the dark casing.
    function outline() {
        if (!map.getLayer('openet-area-line')) return;
        var casing = OH2O.colors.frameCasing;
        map.setPaintProperty('openet-area-line', 'line-color', map.__oh2oPalette === 'light'
            ? ['case', C._has, ['step', ['feature-state', 'd'], C.NO_FIGURE, breaks[1], casing], casing]
            : casing);
    }
    OH2O.onBase(map, outline);
    function draw(choice) {
        breaks = C.BREAKS[choice.kind] || C.BREAKS.month;
        map.setPaintProperty('openet-area-fill', 'fill-color', C.fillPaint(breaks)['fill-color']);
        outline();
        ramp(breaks);
        fetch(cfg.depths + '?' + choice.query).then(function (r) { return r.json(); }).then(function (data) {
            depths = data.fields || {};
            map.removeFeatureState({ source: 'openet-area' });
            var n = 0;
            Object.keys(depths).forEach(function (k) {
                map.setFeatureState({ source: 'openet-area', id: Number(k) }, { d: depths[k] });
                n++;
            });
            rows.hidden = n === 0;
            direction.hidden = n === 0;
            empty.hidden = n !== 0;
            empty.textContent = n ? '' : W.empty.replace('{period}', choice.label);
        });
    }

    // With crop ET on, the fields carry the colour: the use areas keep only their outline, in
    // the selection colour; the aerial is greyed and dimmed under them; the wells' names step
    // back (their marks stay, and a click still names one).
    var uaBox = document.querySelector('#controls input[data-layers*="parcels-fill"]');
    var shown = false;
    function setIf(id, kind, prop, value) {
        if (!map.getLayer(id)) return;
        if (kind === 'layout') map.setLayoutProperty(id, prop, value); else map.setPaintProperty(id, prop, value);
    }
    function quiet() {
        var on = shown;
        setIf('parcels-fill', 'layout', 'visibility', (on || !(uaBox && uaBox.checked)) ? 'none' : 'visible');
        setIf('parcels-outline', 'paint', 'line-color', on ? OH2O.colors.selection : OH2O.colors.useAreaLine);
        setIf('aerial-tiles', 'paint', 'raster-saturation', on ? -0.7 : 0);
        setIf('aerial-tiles', 'paint', 'raster-brightness-max', on ? 0.75 : 1);
        var wellsBox = document.querySelector('#controls input[data-layers*="wells-points"]');
        setIf('wells-label', 'layout', 'visibility', (on || (wellsBox && !wellsBox.checked)) ? 'none' : 'visible');
    }
    function show(on) {
        shown = on;
        block.hidden = !on;
        if (others) others.style.marginTop = on ? '12px' : '';
        legend.style.display = (on || others) ? '' : 'none';
        quiet();
        if (on && !loaded) {
            loaded = true;
            fetch(cfg.outlines).then(function (r) { return r.json(); }).then(function (fc) {
                map.getSource('openet-area').setData(fc);
                if (badge) badge.textContent = fc.features.length;
                draw(cfg.choices[Number(select.value)]);
            });
        }
    }
    if (badge && cfg.count != null) badge.textContent = cfg.count;
    box.addEventListener('change', function () { show(box.checked); });
    // The panel's own boxes turn the use areas and wells back on: keep them quiet while crop ET shows.
    ['parcels-fill', 'wells-points'].forEach(function (id) {
        var b = document.querySelector('#controls input[data-layers*="' + id + '"]');
        if (b) b.addEventListener('change', function () { if (shown) window.setTimeout(quiet, 0); });
    });
    // A basemap switch rebuilds the aerial's paint: put the greying back.
    map.on('styledata', function () { if (shown && map.getLayer('aerial-tiles')) quiet(); });
    select.addEventListener('change', function () { draw(cfg.choices[Number(select.value)]); });

    var popup = null;
    map.on('click', 'openet-area-fill', function (e) {
        var f = e.features[0], id = f.id, d = depths[String(id)];
        var choice = cfg.choices[Number(select.value)];
        var html = OH2O.popupHtml({
            title: W.field.replace('{id}', id),
            lines: [
                f.properties.a != null ? W.acres.replace('{n}', fmt(f.properties.a)) : null,
                W.depth.replace('{period}', choice.label) + ': ' + (d != null ? fmt(d) + ' in' : W.noFigure)
            ],
            link: { href: cfg.field.replace('/0/', '/' + id + '/'), text: W.view }
        });
        if (popup) { popup.remove(); popup = null; }
        // A record drawn above the field (a well, a point of diversion) opens its own popup
        // (map-engine's handler, which runs after this one); the field's lines then go under it
        // in the same popup, so a field under a record can still be opened.
        var above = Object.keys((window.MAP_CONFIG && MAP_CONFIG.popups) || {}).filter(function (l) { return map.getLayer(l); });
        var covered = above.length && map.queryRenderedFeatures(e.point, { layers: above }).length;
        window.setTimeout(function () {
            if (covered) {
                var open = document.querySelectorAll('.maplibregl-popup-content');
                var host = open[open.length - 1];
                if (host) {
                    var part = document.createElement('div');
                    part.className = 'popup-openet-field';
                    part.innerHTML = html;
                    host.appendChild(part);
                    return;
                }
            }
            popup = new maplibregl.Popup({ maxWidth: '280px' }).setLngLat(e.lngLat).setHTML(html).addTo(map);
        }, 0);
    });
    map.on('mouseenter', 'openet-area-fill', function () { map.getCanvas().style.cursor = 'pointer'; });
    map.on('mouseleave', 'openet-area-fill', function () { map.getCanvas().style.cursor = ''; });
};
