const elements = {
  connection: document.querySelector('#connection-state'), indicator: document.querySelector('#indicator'),
  mqttInputState: document.querySelector('#mqtt-input-state'), inputCounts: document.querySelector('#input-counts'),
  mode: document.querySelector('#mode-summary'), anchorSummary: document.querySelector('#anchor-summary'), mqttSummary: document.querySelector('#mqtt-summary'),
  dimension: document.querySelector('#dimension'), zMin: document.querySelector('#z-min'), zMax: document.querySelector('#z-max'), smoothing: document.querySelector('#smoothing'),
  mqttRaw: document.querySelector('#mqtt-raw'), mqttSmooth: document.querySelector('#mqtt-smooth'), clearPositions: document.querySelector('#clear-positions'),
  anchors: document.querySelector('#anchors'), message: document.querySelector('#message'), liveMessage: document.querySelector('#live-message'), stream: document.querySelector('#position-stream'),
  positions: document.querySelector('#positions'), positionsTable: document.querySelector('#positions-table'), emptyLive: document.querySelector('#empty-live'),
  map: document.querySelector('#position-map'), mapFloor: document.querySelector('#map-floor'), mapGrid: document.querySelector('#map-grid'),
  mapAnchors: document.querySelector('#map-anchors'), mapTags: document.querySelector('#map-tags'), mapSummary: document.querySelector('#map-summary'),
  unconfiguredPanel: document.querySelector('#unconfigured-panel'), unconfiguredAnchors: document.querySelector('#unconfigured-anchors')
};
let configuration;
let mapBounds;
let anchorStates = {};
const livePositions = { raw: new Map(), smooth: new Map() };
const hiddenTags = new Set();
const SVG_NS = 'http://www.w3.org/2000/svg';

function svgElement(name, attributes = {}) {
  const element = document.createElementNS(SVG_NS, name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  return element;
}

function initialMapBounds(anchors) {
  if (anchors.length === 0) return { minX: 0, maxX: 10, minY: 0, maxY: 5 };
  const xs = anchors.map(anchor => Number(anchor.x));
  const ys = anchors.map(anchor => Number(anchor.y));
  return {
    minX: Math.min(...xs) - 0.75,
    maxX: Math.max(...xs) + 0.75,
    minY: Math.min(...ys) - 0.75,
    maxY: Math.max(...ys) + 0.75
  };
}

function renderMap() {
  if (!configuration) return;
  const anchors = configuration.anchors;
  const positions = [...livePositions[elements.stream?.value || 'raw'].values()].filter(position => !hiddenTags.has(position.tag_id));
  if (!mapBounds) mapBounds = initialMapBounds(anchors);
  for (const position of positions) {
    mapBounds.minX = Math.min(mapBounds.minX, Number(position.x) - 0.5);
    mapBounds.maxX = Math.max(mapBounds.maxX, Number(position.x) + 0.5);
    mapBounds.minY = Math.min(mapBounds.minY, Number(position.y) - 0.5);
    mapBounds.maxY = Math.max(mapBounds.maxY, Number(position.y) + 0.5);
  }

  const { minX, maxX, minY, maxY } = mapBounds;
  const width = 800, height = 480;
  const margin = elements.map.clientWidth < 560 ? 24 : 42;
  const scale = Math.min((width - margin * 2) / Math.max(maxX - minX, 1), (height - margin * 2) / Math.max(maxY - minY, 1));
  const drawWidth = (maxX - minX) * scale, drawHeight = (maxY - minY) * scale;
  const offsetX = (width - drawWidth) / 2, offsetY = (height - drawHeight) / 2;
  const project = point => ({
    x: offsetX + (Number(point.x) - minX) * scale,
    y: height - offsetY - (Number(point.y) - minY) * scale
  });

  elements.mapSummary.textContent = `${anchors.length} anchors · ${positions.length} tags`;
  elements.mapFloor.setAttribute('x', offsetX);
  elements.mapFloor.setAttribute('y', offsetY);
  elements.mapFloor.setAttribute('width', drawWidth);
  elements.mapFloor.setAttribute('height', drawHeight);
  const grid = [];
  for (let metre = Math.ceil(minX); metre <= Math.floor(maxX); metre++) {
    const x = project({ x: metre, y: minY }).x;
    grid.push(svgElement('line', { x1: x, y1: offsetY, x2: x, y2: offsetY + drawHeight, class: 'map-grid-line' }));
    const label = svgElement('text', { x, y: offsetY + drawHeight + 18, class: 'map-axis-label', 'text-anchor': 'middle' });
    label.textContent = `${metre}m`; grid.push(label);
  }
  for (let metre = Math.ceil(minY); metre <= Math.floor(maxY); metre++) {
    const y = project({ x: minX, y: metre }).y;
    grid.push(svgElement('line', { x1: offsetX, y1: y, x2: offsetX + drawWidth, y2: y, class: 'map-grid-line' }));
    const label = svgElement('text', { x: offsetX - 7, y: y + 4, class: 'map-axis-label', 'text-anchor': 'end' });
    label.textContent = `${metre}m`; grid.push(label);
  }
  elements.mapGrid.replaceChildren(...grid);

  elements.mapAnchors.replaceChildren(...anchors.map(anchor => {
    const point = project(anchor);
    const group = svgElement('g');
    const circle = svgElement('circle', { cx: point.x, cy: point.y, r: 10, class: `map-anchor ${anchorStates[anchor.id] || 'down'}` });
    const horizontal = svgElement('line', { x1: point.x - 4, y1: point.y, x2: point.x + 4, y2: point.y, stroke: '#102030', 'stroke-width': 2 });
    const vertical = svgElement('line', { x1: point.x, y1: point.y - 4, x2: point.x, y2: point.y + 4, stroke: '#102030', 'stroke-width': 2 });
    const label = svgElement('text', { x: point.x, y: point.y + 27, class: 'map-label', 'text-anchor': 'middle' });
    label.textContent = anchor.id.slice(-6);
    group.append(circle, horizontal, vertical, label);
    return group;
  }));

  elements.mapTags.replaceChildren(...positions.map(position => {
    const point = project(position);
    const group = svgElement('g');
    const pulse = svgElement('circle', { cx: point.x, cy: point.y, r: 18, class: 'map-tag-pulse' });
    const marker = svgElement('rect', { x: point.x - 8, y: point.y - 8, width: 16, height: 16, rx: 3, class: 'map-tag' });
    const label = svgElement('text', { x: point.x, y: point.y - 16, class: 'map-label', 'text-anchor': 'middle' });
    label.textContent = position.tag_id.slice(-6);
    group.append(pulse, marker, label);
    return group;
  }));
}

function anchorRow(anchor = { id: '', x: 0, y: 0, z: 0 }) {
  const row = document.querySelector('#anchor-row').content.firstElementChild.cloneNode(true);
  row.dataset.anchorId = anchor.id;
  row.querySelector('.anchor-id').value = anchor.id;
  row.querySelector('.anchor-x').value = anchor.x;
  row.querySelector('.anchor-y').value = anchor.y;
  row.querySelector('.anchor-z').value = anchor.z;
  row.querySelector('.remove').onclick = () => row.remove();
  return row;
}

function renderConfiguration(config) {
  configuration = config;
  mapBounds = initialMapBounds(config.anchors);
  elements.dimension.value = String(config.dimension);
  elements.zMin.value = config.z_min ?? '';
  elements.zMax.value = config.z_max ?? '';
  syncZBoundsVisibility();
  elements.smoothing.checked = config.smoothing_enabled;
  elements.mqttRaw.checked = config.mqtt_output.enabled && config.mqtt_output.streams.includes('raw');
  elements.mqttSmooth.checked = config.mqtt_output.enabled && config.mqtt_output.streams.includes('smooth');
  syncSmoothOutputAvailability();
  elements.anchors.replaceChildren(...config.anchors.map(anchorRow));
  elements.mode.textContent = `${config.dimension}D`;
  elements.anchorSummary.textContent = String(config.anchors.length);
  elements.mqttSummary.textContent = config.mqtt_output.enabled ? config.mqtt_output.streams.join(' + ') : 'Disabled';
  renderMap();
}

function syncZBoundsVisibility() {
  const visible = Number(elements.dimension.value) === 2.5;
  if (visible && elements.zMin.value === '') elements.zMin.value = '0';
  if (visible && elements.zMax.value === '') elements.zMax.value = '0';
  for (const element of document.querySelectorAll('.z-bound')) element.hidden = !visible;
}

function syncSmoothOutputAvailability() {
  elements.mqttSmooth.disabled = !elements.smoothing.checked;
  if (elements.mqttSmooth.disabled) elements.mqttSmooth.checked = false;
}

async function loadConfiguration() {
  const response = await fetch('/api/config');
  if (!response.ok) throw new Error('Configuration is unavailable');
  renderConfiguration(await response.json());
}

async function refreshStatus() {
  try {
    const response = await fetch('/api/status');
    if (!response.ok) return;
    const { anchors } = await response.json();
    anchorStates = anchors;
    for (const row of elements.anchors.rows) {
      const badge = row.querySelector('.anchor-status');
      const state = anchors[row.dataset.anchorId] || 'down';
      badge.textContent = state;
      badge.className = `anchor-status ${state}`;
    }
    const configuredIds = new Set([...elements.anchors.rows].map(row => row.dataset.anchorId));
    const unconfigured = Object.entries(anchors).filter(([id]) => !configuredIds.has(id));
    elements.unconfiguredPanel.hidden = unconfigured.length === 0;
    elements.unconfiguredAnchors.replaceChildren(...unconfigured.map(([id, status]) => {
      const item = document.createElement('div');
      item.className = 'detected-anchor';
      const badge = document.createElement('span');
      badge.className = `anchor-status ${status}`;
      badge.textContent = status;
      const code = document.createElement('code');
      code.textContent = id;
      item.append(badge, code);
      return item;
    }));
    const counts = Object.values(anchors).reduce((result, state) => ({ ...result, [state]: (result[state] || 0) + 1 }), {});
    elements.anchorSummary.textContent = `${counts.active || 0} active · ${counts.idle || 0} idle · ${counts.down || 0} down`;
    renderMap();
  } catch (_) { /* WebSocket state already reports connectivity. */ }
}

async function refreshDiagnostics() {
  try {
    const response = await fetch('/api/diagnostics');
    if (!response.ok) return;
    const diagnostics = await response.json();
    elements.mqttInputState.textContent = diagnostics.mqtt.connected ? '●' : '○';
    elements.mqttInputState.className = diagnostics.mqtt.connected ? '' : 'offline';
    elements.mqttInputState.setAttribute('aria-label', diagnostics.mqtt.connected ? 'MQTT input online' : 'MQTT input offline');
    const uwb = diagnostics.input.uwb;
    const keepalive = diagnostics.input.keepalive;
    elements.inputCounts.textContent = `UWB ${uwb.accepted}/${uwb.received} - Keepalive ${keepalive.accepted}/${keepalive.received}`;
    elements.inputCounts.title = diagnostics.input.packet_topic;
  } catch (_) { /* The next polling cycle retries. */ }
}

function formConfiguration() {
  const selectedStreams = [
    ...(elements.mqttRaw.checked ? ['raw'] : []),
    ...(elements.mqttSmooth.checked ? ['smooth'] : [])
  ];
  const dimension = Number(elements.dimension.value);
  const next = {
    ...configuration,
    dimension,
    smoothing_enabled: elements.smoothing.checked,
    anchors: [...elements.anchors.rows].map(row => ({
      id: row.querySelector('.anchor-id').value.trim().toLowerCase(),
      x: Number(row.querySelector('.anchor-x').value), y: Number(row.querySelector('.anchor-y').value), z: Number(row.querySelector('.anchor-z').value)
    })),
    mqtt_output: {
      ...configuration.mqtt_output,
      enabled: selectedStreams.length > 0,
      streams: selectedStreams.length > 0 ? selectedStreams : ['raw']
    }
  };
  if (dimension === 2.5) {
    next.z_min = Number(elements.zMin.value);
    next.z_max = Number(elements.zMax.value);
  } else {
    delete next.z_min;
    delete next.z_max;
  }
  return next;
}

async function saveConfiguration() {
  if (!window.confirm('Replace the current RTLS configuration with these values?')) return;
  elements.message.textContent = 'Saving…';
  const response = await fetch('/api/config', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(formConfiguration()) });
  const body = await response.json();
  if (!response.ok) { elements.message.textContent = `Not saved: ${body.error}`; return; }
  renderConfiguration(body);
  elements.message.textContent = 'Configuration saved.';
  refreshStatus();
}

async function clearSavedPositions() {
  if (!window.confirm('Clear all saved tags? This does not change anchor configuration.')) return;
  elements.liveMessage.textContent = 'Clearing saved tags…';
  const response = await fetch('/api/positions/clear', { method: 'POST' });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) { elements.liveMessage.textContent = `Not cleared: ${body.error || response.statusText}`; return; }
  livePositions.raw.clear();
  livePositions.smooth.clear();
  renderPositions();
  elements.liveMessage.textContent = 'Saved tags cleared.';
}

function formatLastSeen(position) {
  if (!position.localized_at) return '—';
  const localizedAt = new Date(position.localized_at);
  const ageSeconds = Math.max(0, Math.round((Date.now() - localizedAt.getTime()) / 1000));
  return `${localizedAt.toLocaleTimeString()} (${ageSeconds}s ago)`;
}

function renderPositions() {
  const positions = [...livePositions[elements.stream.value].values()];
  const activeTagIds = positions.map(position => position.tag_id);
  for (const tagId of [...hiddenTags]) if (!activeTagIds.includes(tagId)) hiddenTags.delete(tagId);
  const showZ = Number(configuration?.dimension ?? 2) !== 2;
  const zHeader = elements.positionsTable.querySelector('th:nth-child(4)');
  if (zHeader) zHeader.hidden = !showZ;
  elements.emptyLive.hidden = positions.length > 0;
  elements.positionsTable.hidden = positions.length === 0;
  renderMap();
  elements.positions.replaceChildren(...positions.map(position => {
    const row = document.createElement('tr');
    const hidden = hiddenTags.has(position.tag_id);
    if (hidden) row.className = 'tag-row-hidden';
    const values = [position.tag_id, position.x.toFixed(3), position.y.toFixed(3), position.z.toFixed(3), formatLastSeen(position)];
    values.forEach((value, index) => {
      const cell = document.createElement('td');
      cell.textContent = value;
      if (index === 3) cell.hidden = !showZ;
      row.append(cell);
    });
    const actionCell = document.createElement('td');
    const button = document.createElement('button');
    button.type = 'button';
    button.className = `tag-toggle ${hidden ? 'hidden-tag' : 'visible'}`;
    button.setAttribute('aria-pressed', String(!hidden));
    button.textContent = hidden ? 'Show' : 'Hide';
    button.onclick = () => {
      if (hiddenTags.has(position.tag_id)) hiddenTags.delete(position.tag_id); else hiddenTags.add(position.tag_id);
      renderPositions();
    };
    actionCell.append(button);
    row.append(actionCell);
    return row;
  }));
}

function connect() {
  const protocol = location.protocol === 'https:' ? 'wss' : 'ws';
  const socket = new WebSocket(`${protocol}://${location.host}/ws`);
  socket.onopen = () => { elements.connection.textContent = 'Connected'; elements.indicator.className = 'online'; };
  socket.onmessage = ({ data }) => {
    const event = JSON.parse(data);
    if (event.type === 'position' && livePositions[event.stream]) {
      livePositions[event.stream].set(event.position.tag_id, { ...event.position, localized_at: event.position.localized_at || new Date().toISOString() });
      renderPositions();
    }
    if (event.type === 'positions_cleared') {
      livePositions.raw.clear();
      livePositions.smooth.clear();
      hiddenTags.clear();
      renderPositions();
    }
  };
  socket.onclose = () => { elements.connection.textContent = 'Reconnecting'; elements.indicator.className = ''; setTimeout(connect, 1500); };
  socket.onerror = () => socket.close();
}

document.querySelector('#add-anchor').onclick = () => elements.anchors.append(anchorRow());
document.querySelector('#save').onclick = saveConfiguration;
elements.clearPositions.onclick = clearSavedPositions;
elements.dimension.onchange = syncZBoundsVisibility;
elements.stream.onchange = renderPositions;
elements.smoothing.onchange = syncSmoothOutputAvailability;
loadConfiguration().then(() => { refreshStatus(); refreshDiagnostics(); }).catch(error => { elements.message.textContent = error.message; });
setInterval(() => { refreshStatus(); refreshDiagnostics(); renderPositions(); }, 2000);
connect();
