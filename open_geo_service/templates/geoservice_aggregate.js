// The dataset page's "Values per area" panel (system/aggregate_preview.py). It fills the
// collection, range and statistic into the process graph the page carries, runs it through
// POST /result, and shows the period (and class) chosen as a choropleth over the collection's
// vector tiles and a table of its areas by name; the CSV download holds every period. MapLibre
// and PMTiles load with the first result, not with the page.
(function () {
  var form = document.querySelector("[data-aggregate-form]");
  if (!form) return;
  var panel = form.closest(".aggregate-preview");
  var template = JSON.parse(panel.querySelector("[data-aggregate-graph]").textContent);
  var features = form.getAttribute("data-features-url");
  var status = form.querySelector("[data-aggregate-status]");
  var error = form.querySelector("[data-aggregate-error]");
  var button = form.querySelector("button[type=submit]");
  var result = panel.querySelector("[data-aggregate-result]");
  var periodSelect = panel.querySelector("[data-aggregate-period]");
  var classField = panel.querySelector("[data-aggregate-class-field]");
  var classSelect = panel.querySelector("[data-aggregate-class]");
  var heading = panel.querySelector("[data-aggregate-heading]");
  var table = panel.querySelector("[data-aggregate-table]");
  var legend = panel.querySelector("[data-aggregate-legend]");
  var count = panel.querySelector("[data-aggregate-count]");
  var download = panel.querySelector("[data-aggregate-download]");
  var categorical = form.getAttribute("data-categorical") === "true";

  // Light to dark, low to high: the values are amounts, so a single-hue ramp reads as more or less.
  var RAMP = ["#ffffcc", "#a1dab4", "#41b6c4", "#2c7fb8", "#253494"];
  var NO_VALUE = "#d5dde5";
  var MISSING = -1e30; // a feature with no value in the map's match expression
  var TABLE_ROWS = 500;
  var current = null; // the result shown: collection, id property, names, columns and rows
  var map = null;
  var mapLoading = null;

  function parseCsv(text) {
    var rows = [];
    var row = [];
    var field = "";
    var quoted = false;
    for (var i = 0; i < text.length; i++) {
      var c = text[i];
      if (quoted) {
        if (c === '"' && text[i + 1] === '"') {
          field += '"';
          i++;
        } else if (c === '"') quoted = false;
        else field += c;
      } else if (c === '"') quoted = true;
      else if (c === ",") {
        row.push(field);
        field = "";
      } else if (c === "\n" || c === "\r") {
        if (c === "\r" && text[i + 1] === "\n") i++;
        row.push(field);
        rows.push(row);
        row = [];
        field = "";
      } else field += c;
    }
    if (field || row.length) {
      row.push(field);
      rows.push(row);
    }
    return rows.filter(function (cells) {
      return cells.length > 1;
    });
  }

  // The result's columns: `feature_id`, a period column, for class shares `class` and
  // `class_label`, and the value, named after the dataset's variable, last.
  function columnsOf(header) {
    var value = header.length - 1;
    var period = header.findIndex(function (name, index) {
      return index !== value && ["feature_id", "class", "class_label"].indexOf(name) < 0;
    });
    return { feature: header.indexOf("feature_id"), period: period, series: header.indexOf("class_label"), value: value };
  }

  function number(cell) {
    return cell === "" ? NaN : Number(cell);
  }

  function format(value) {
    if (isNaN(value)) return "No value";
    if (categorical) return Math.round(value * 1000) / 10 + "%";
    return Number(value).toPrecision(4).replace(/\.?0+$/, "");
  }

  function unique(rows, index) {
    var seen = [];
    rows.forEach(function (row) {
      if (seen.indexOf(row[index]) < 0) seen.push(row[index]);
    });
    return seen;
  }

  function options(select, values) {
    select.replaceChildren.apply(
      select,
      values.map(function (value) {
        var option = document.createElement("option");
        option.value = option.textContent = value;
        return option;
      })
    );
  }

  function nameOf(id) {
    return current.names[id] || id;
  }

  async function namesOf(collection) {
    try {
      var response = await fetch(features + encodeURIComponent(collection) + "/names");
      return response.ok ? await response.json() : {};
    } catch (e) {
      return {}; // the table then names areas by id
    }
  }

  async function loadMap(bbox) {
    var maplibregl = await import("https://unpkg.com/maplibre-gl@6.7.0/dist/maplibre-gl.mjs");
    var pmtiles = await import("https://esm.sh/pmtiles@4.5.0");
    maplibregl.addProtocol("pmtiles", new pmtiles.Protocol().tile);
    var created = new maplibregl.Map({
      container: panel.querySelector("[data-aggregate-map]"),
      style: { version: 8, sources: {}, layers: [{ id: "background", type: "background", paint: { "background-color": "#f4f6f8" } }] },
      bounds: bbox || undefined,
      fitBoundsOptions: { padding: 16 },
      attributionControl: { compact: true },
    });
    created.addControl(new maplibregl.NavigationControl({ showCompass: false }));
    var popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false });
    created.on("mousemove", "areas-fill", function (event) {
      var id = String(event.features[0].properties[current.idProperty]);
      popup.setLngLat(event.lngLat).setText(nameOf(id) + ": " + format(valueOf(id))).addTo(created);
    });
    created.on("mouseleave", "areas-fill", function () {
      popup.remove();
    });
    await new Promise(function (resolve) {
      created.once("load", resolve);
    });
    return created;
  }

  var shown = {}; // feature id -> value for the period (and class) chosen

  function valueOf(id) {
    return Object.prototype.hasOwnProperty.call(shown, id) ? shown[id] : NaN;
  }

  function drawMap(low, high) {
    var ids = Object.keys(shown).filter(function (id) {
      return !isNaN(shown[id]);
    });
    var value = MISSING; // a match needs at least one label
    if (ids.length) {
      value = ["match", ["to-string", ["get", current.idProperty]]];
      ids.forEach(function (id) {
        value.push(id, shown[id]);
      });
      value.push(MISSING);
    }
    var ramp =
      high > low
        ? ["interpolate", ["linear"], value].concat(
            RAMP.flatMap(function (color, index) {
              return [low + ((high - low) * index) / (RAMP.length - 1), color];
            })
          )
        : RAMP[2];
    var source = "areas-" + current.collection;
    ["areas-fill", "areas-line"].forEach(function (layer) {
      if (map.getLayer(layer)) map.removeLayer(layer);
    });
    if (!map.getSource(source)) {
      var tiles = new URL(features + encodeURIComponent(current.collection) + "/data.pmtiles", location.href);
      map.addSource(source, { type: "vector", url: "pmtiles://" + tiles });
    }
    var fill = ["case", ["==", value, MISSING], NO_VALUE, ramp];
    map.addLayer({ id: "areas-fill", type: "fill", source: source, "source-layer": "features", paint: { "fill-color": fill, "fill-opacity": 0.85 } });
    map.addLayer({ id: "areas-line", type: "line", source: source, "source-layer": "features", paint: { "line-color": "#ffffff", "line-width": 0.5 } });
  }

  function drawLegend(low, high, any) {
    var bar = document.createElement("span");
    bar.className = "ramp-bar";
    bar.style.setProperty("--ramp", "linear-gradient(to right, " + RAMP.join(", ") + ")");
    var labels = document.createElement("span");
    labels.className = "hint";
    labels.textContent = any ? format(low) + " to " + format(high) : "No values for this period";
    legend.replaceChildren(bar, labels);
  }

  // One row per area for the period (and class) chosen, by name; the CSV holds the rest.
  function drawTable() {
    var areas = Object.keys(shown).sort(function (a, b) {
      return nameOf(a).localeCompare(nameOf(b));
    });
    var head = document.createElement("thead");
    var headRow = head.insertRow();
    var unit = form.getAttribute("data-unit");
    var valueHeading = categorical ? "Share" : unit ? "Value (" + unit + ")" : "Value";
    [["Area", ""], [valueHeading, "numeric"]].forEach(function (column) {
      var th = document.createElement("th");
      th.scope = "col";
      th.textContent = column[0];
      th.className = column[1];
      headRow.appendChild(th);
    });
    var body = document.createElement("tbody");
    areas.slice(0, TABLE_ROWS).forEach(function (id) {
      var tr = body.insertRow();
      var area = tr.insertCell();
      area.textContent = nameOf(id);
      area.title = id;
      var value = tr.insertCell();
      value.className = "numeric";
      value.textContent = format(shown[id]);
    });
    table.replaceChildren(head, body);
    heading.textContent = periodSelect.value + (current.columns.series >= 0 ? ", " + classSelect.value : "");
    count.textContent = (areas.length > TABLE_ROWS ? "The first " + TABLE_ROWS + " of " : "") + areas.length + " areas. ";
  }

  function render() {
    var columns = current.columns;
    shown = {};
    current.rows.forEach(function (row) {
      if (row[columns.period] !== periodSelect.value) return;
      if (columns.series >= 0 && row[columns.series] !== classSelect.value) return;
      shown[row[columns.feature]] = number(row[columns.value]);
    });
    var values = Object.values(shown).filter(function (value) {
      return !isNaN(value);
    });
    var low = categorical ? 0 : values.length ? Math.min.apply(null, values) : 0;
    var high = categorical ? 1 : values.length ? Math.max.apply(null, values) : 0;
    drawMap(low, high);
    drawLegend(low, high, values.length > 0);
    drawTable();
  }

  async function show(text, collection, names) {
    var rows = parseCsv(text);
    var header = rows.shift() || [];
    var option = form.elements.areas.selectedOptions[0];
    current = {
      collection: collection,
      idProperty: option.getAttribute("data-id-property"),
      bbox: JSON.parse(option.getAttribute("data-bbox")),
      names: names,
      columns: columnsOf(header),
      rows: rows,
    };
    var periods = unique(rows, current.columns.period);
    options(periodSelect, periods);
    periodSelect.value = periods[periods.length - 1];
    classField.hidden = current.columns.series < 0;
    if (current.columns.series >= 0) options(classSelect, unique(rows, current.columns.series));
    if (download.href.startsWith("blob:")) URL.revokeObjectURL(download.href);
    download.href = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
    download.download = collection + ".csv";
    result.hidden = false;
    if (!map) {
      mapLoading = mapLoading || loadMap(current.bbox);
      map = await mapLoading;
    } else if (current.bbox) map.fitBounds(current.bbox, { padding: 16 });
    render();
  }

  periodSelect.addEventListener("change", render);
  classSelect.addEventListener("change", render);

  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    var graph = JSON.parse(JSON.stringify(template));
    var collection = form.elements.areas.value;
    graph.areas.arguments.id = collection;
    graph.zonal.arguments.reducer = form.elements.statistic.value;
    if (form.elements.start) graph.load.arguments.temporal_extent = [form.elements.start.value, form.elements.end.value];
    error.hidden = true;
    button.disabled = true;
    status.textContent = "Computing…";
    var started = performance.now();
    try {
      var names = namesOf(collection); // read while the values are computed
      var response = await fetch(form.getAttribute("data-result-url"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ process: { process_graph: graph } }),
      });
      var text = await response.text();
      if (!response.ok) {
        var message = text;
        try {
          var parsed = JSON.parse(text);
          message = parsed.message || parsed.detail || text;
        } catch (e) {}
        throw new Error(typeof message === "string" ? message : JSON.stringify(message));
      }
      status.textContent = "Computed in " + ((performance.now() - started) / 1000).toFixed(1) + " s.";
      await show(text, collection, await names);
    } catch (e) {
      status.textContent = "";
      error.textContent = "The preview failed: " + (e.message || e);
      error.hidden = false;
    } finally {
      button.disabled = false;
    }
  });
})();
