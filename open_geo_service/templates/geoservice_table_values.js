// A table dataset's values for one period, on its page (system/dataset_values.py). The rows come
// from /tables/{id}/rows for the period chosen; which column is the feature, its name, its
// collection and its values comes from the table's schema, so a table of any schema is shown.
// The other key columns (class, reducer, or a template's own) become choices where a period's
// rows hold more than one value. With a feature and a collection column the values are also
// drawn over the collection's vector tiles; MapLibre and PMTiles load only then.
(function () {
  var panel = document.querySelector("[data-table-values]");
  if (!panel) return;
  var described = JSON.parse(panel.querySelector("[data-columns]").textContent);
  var columns = described.columns;
  var units = described.units;
  var rowsUrl = panel.getAttribute("data-rows-url");
  var featuresUrl = panel.getAttribute("data-features-url");
  var choicesGrid = panel.querySelector("[data-choices]");
  var periodSelect = panel.querySelector("[data-period]");
  var status = panel.querySelector("[data-status]");
  var error = panel.querySelector("[data-error]");
  var mapBox = panel.querySelector("[data-map]");
  var legend = panel.querySelector("[data-legend]");
  var table = panel.querySelector("[data-table]");
  var count = panel.querySelector("[data-count]");
  var csv = panel.querySelector("[data-csv]");

  // Light to dark, low to high: a single-hue ramp reads as more or less.
  var RAMP = ["#ffffcc", "#a1dab4", "#41b6c4", "#2c7fb8", "#253494"];
  var NO_VALUE = "#d5dde5";
  var MISSING = -1e30; // a feature with no value, in the map's match expression
  var TABLE_ROWS = 500;
  var LEFT_OUT = ["written_at", "computed_at", "period_end"]; // bookkeeping, not values

  var rows = [];
  var choices = []; // { column, select } for each column a period's rows hold several values in
  var collections = {}; // collection id -> promise of { record, names }
  var map = null;
  var mapLoading = null;
  var drawn = { idProperty: "", names: {}, values: {} }; // what the map shows, for its popup

  function text(value) {
    return value === null || value === undefined ? "" : String(value);
  }

  function format(value) {
    if (value === null || value === undefined || value === "" || isNaN(value)) return "No value";
    return String(Number(Number(value).toPrecision(4)));
  }

  function field(id, label, values, previous) {
    var wrapper = document.createElement("div");
    wrapper.className = "field";
    wrapper.setAttribute("data-choice", "");
    var labelEl = document.createElement("label");
    labelEl.htmlFor = id;
    labelEl.textContent = label;
    var select = document.createElement("select");
    select.id = id;
    values.forEach(function (value) {
      var option = document.createElement("option");
      option.value = value;
      option.textContent = value === "" ? "(none)" : value;
      select.appendChild(option);
    });
    if (values.indexOf(previous) >= 0) select.value = previous;
    select.addEventListener("change", render);
    wrapper.append(labelEl, select);
    choicesGrid.appendChild(wrapper);
    return select;
  }

  // A choice for each column whose rows of this period hold more than one value, keeping what
  // was chosen where it still applies; a value column choice when the schema has several.
  function buildChoices() {
    var previous = {};
    choices.forEach(function (choice) {
      previous[choice.column] = choice.select.value;
    });
    choicesGrid.querySelectorAll("[data-choice]").forEach(function (node) {
      node.remove();
    });
    choices = [];
    var keyed = (columns.collection ? [columns.collection] : []).concat(columns.series);
    keyed.forEach(function (column) {
      var values = [];
      rows.forEach(function (row) {
        if (values.indexOf(text(row[column])) < 0) values.push(text(row[column]));
      });
      if (values.length > 1) {
        choices.push({ column: column, select: field("table-values-" + column, column, values.sort(), previous[column]) });
      }
    });
    if (columns.values.length > 1) {
      choices.push({ column: null, select: field("table-values-value", "Value", columns.values, previous[null]) });
    }
  }

  function chosenValueColumn() {
    var choice = choices.find(function (item) {
      return item.column === null;
    });
    return choice ? choice.select.value : columns.values[0];
  }

  function chosenRows() {
    return rows.filter(function (row) {
      return choices.every(function (choice) {
        return choice.column === null || text(row[choice.column]) === choice.select.value;
      });
    });
  }

  function collectionOf(id) {
    if (!collections[id]) {
      var base = featuresUrl + encodeURIComponent(id);
      collections[id] = Promise.all([
        fetch(base).then(function (response) {
          return response.ok ? response.json() : null;
        }),
        columns.name
          ? Promise.resolve({})
          : fetch(base + "/names").then(function (response) {
              return response.ok ? response.json() : {};
            }),
      ]).then(function (both) {
        return { record: both[0], names: both[1] };
      });
    }
    return collections[id];
  }

  async function loadMap(bounds) {
    var maplibregl = await import("https://unpkg.com/maplibre-gl@6.7.0/dist/maplibre-gl.mjs");
    var pmtiles = await import("https://esm.sh/pmtiles@4.5.0");
    maplibregl.addProtocol("pmtiles", new pmtiles.Protocol().tile);
    var created = new maplibregl.Map({
      container: mapBox,
      style: { version: 8, sources: {}, layers: [{ id: "background", type: "background", paint: { "background-color": "#f4f6f8" } }] },
      bounds: bounds || undefined,
      fitBoundsOptions: { padding: 16 },
      attributionControl: { compact: true },
    });
    created.addControl(new maplibregl.NavigationControl({ showCompass: false }));
    var popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false });
    ["values-fill", "values-circle"].forEach(function (layer) {
      created.on("mousemove", layer, function (event) {
        var id = text(event.features[0].properties[drawn.idProperty]);
        popup.setLngLat(event.lngLat).setText((drawn.names[id] || id) + ": " + format(drawn.values[id])).addTo(created);
      });
      created.on("mouseleave", layer, function () {
        popup.remove();
      });
    });
    await new Promise(function (resolve) {
      created.once("load", resolve);
    });
    return created;
  }

  async function drawMap(collectionId, record, values, names) {
    var spatial = record.extent && record.extent.spatial;
    var bounds = spatial ? [spatial.xmin, spatial.ymin, spatial.xmax, spatial.ymax] : null;
    mapBox.hidden = legend.hidden = false;
    if (!map) {
      mapLoading = mapLoading || loadMap(bounds);
      map = await mapLoading;
    }
    drawn = { idProperty: record.id_property, names: names, values: values };
    var ids = Object.keys(values).filter(function (id) {
      return values[id] !== null && !isNaN(values[id]);
    });
    var numbers = ids.map(function (id) {
      return values[id];
    });
    var low = numbers.length ? Math.min.apply(null, numbers) : 0;
    var high = numbers.length ? Math.max.apply(null, numbers) : 0;
    var value = MISSING; // a match needs at least one label
    if (ids.length) {
      value = ["match", ["to-string", ["get", record.id_property]]];
      ids.forEach(function (id) {
        value.push(id, values[id]);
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
    var color = ["case", ["==", value, MISSING], NO_VALUE, ramp];
    ["values-fill", "values-line", "values-circle"].forEach(function (layer) {
      if (map.getLayer(layer)) map.removeLayer(layer);
    });
    var source = "values-" + collectionId;
    if (!map.getSource(source)) {
      var tiles = new URL(featuresUrl + encodeURIComponent(collectionId) + "/data.pmtiles", location.href);
      map.addSource(source, { type: "vector", url: "pmtiles://" + tiles });
      if (bounds) map.fitBounds(bounds, { padding: 16 });
    }
    var types = record.geometry_types || [];
    var points =
      types.length > 0 &&
      types.every(function (type) {
        return type.indexOf("Point") >= 0;
      });
    var on = { source: source, "source-layer": "features" };
    if (points) {
      map.addLayer(Object.assign({ id: "values-circle", type: "circle", paint: { "circle-color": color, "circle-radius": 5, "circle-stroke-color": "#ffffff", "circle-stroke-width": 1 } }, on));
    } else {
      map.addLayer(Object.assign({ id: "values-fill", type: "fill", paint: { "fill-color": color, "fill-opacity": 0.85 } }, on));
      map.addLayer(Object.assign({ id: "values-line", type: "line", paint: { "line-color": "#ffffff", "line-width": 0.5 } }, on));
    }
    var bar = document.createElement("span");
    bar.className = "ramp-bar";
    bar.style.setProperty("--ramp", "linear-gradient(to right, " + RAMP.join(", ") + ")");
    var labels = document.createElement("span");
    labels.className = "hint";
    labels.textContent = numbers.length ? format(low) + " to " + format(high) : "No values for this period";
    legend.replaceChildren(bar, labels);
  }

  function fillTable(headings, cells, numericFrom) {
    var head = document.createElement("thead");
    var headRow = head.insertRow();
    headings.forEach(function (name, index) {
      var th = document.createElement("th");
      th.scope = "col";
      th.textContent = name;
      if (index >= numericFrom) th.className = "numeric";
      headRow.appendChild(th);
    });
    var body = document.createElement("tbody");
    cells.slice(0, TABLE_ROWS).forEach(function (row) {
      var tr = body.insertRow();
      row.forEach(function (cell, index) {
        var td = tr.insertCell();
        td.textContent = cell.text;
        if (cell.title) td.title = cell.title;
        if (index >= numericFrom) td.className = "numeric";
      });
    });
    table.replaceChildren(head, body);
  }

  async function render() {
    var chosen = chosenRows();
    var valueColumn = chosenValueColumn();
    var unit = units[valueColumn];
    if (!columns.feature) {
      // No features to map: the period's rows as they are, without bookkeeping columns.
      var shown = Object.keys(chosen[0] || {}).filter(function (name) {
        return LEFT_OUT.indexOf(name) < 0;
      });
      fillTable(
        shown,
        chosen.map(function (row) {
          return shown.map(function (name) {
            return { text: columns.values.indexOf(name) >= 0 ? format(row[name]) : text(row[name]) };
          });
        }),
        shown.length
      );
      count.textContent = (chosen.length > TABLE_ROWS ? "The first " + TABLE_ROWS + " of " : "") + chosen.length + " rows. ";
      return;
    }
    var collectionId = columns.collection && chosen.length ? text(chosen[0][columns.collection]) : "";
    var info = collectionId ? await collectionOf(collectionId) : { record: null, names: {} };
    var values = {};
    var names = {};
    chosen.forEach(function (row) {
      var id = text(row[columns.feature]);
      values[id] = row[valueColumn] === null ? null : Number(row[valueColumn]);
      names[id] = (columns.name && row[columns.name]) || info.names[id] || id;
    });
    var ids = Object.keys(values).sort(function (a, b) {
      return names[a].localeCompare(names[b]);
    });
    fillTable(
      ["Feature", unit ? valueColumn + " (" + unit + ")" : valueColumn],
      ids.map(function (id) {
        return [{ text: names[id], title: id }, { text: format(values[id]) }];
      }),
      1
    );
    count.textContent = (ids.length > TABLE_ROWS ? "The first " + TABLE_ROWS + " of " : "") + ids.length + " features. ";
    if (info.record) await drawMap(collectionId, info.record, values, names);
    else mapBox.hidden = legend.hidden = true;
  }

  async function load() {
    var period = periodSelect.value;
    var query = "?start=" + period + "&end=" + period;
    csv.href = rowsUrl + query + "&format=csv";
    error.hidden = true;
    status.textContent = "Loading…";
    try {
      var response = await fetch(rowsUrl + query, { headers: { Accept: "application/json" } });
      if (!response.ok) throw new Error("the rows could not be read (" + response.status + ")");
      rows = (await response.json()).items;
      buildChoices();
      await render();
      status.textContent = "";
    } catch (e) {
      status.textContent = "";
      error.textContent = "The values could not be shown: " + (e.message || e);
      error.hidden = false;
    }
  }

  periodSelect.addEventListener("change", load);
  load();
})();
