// Shared by lab.html and osciloscopio.html: the supply's state in the header,
// the stop button and the camera. Everything is served from this same origin:
// /api is the supply's backend and /camara is go2rtc (see "Lab page" in the README).
export const $ = id => document.getElementById(id);
export const wsUrl = path => location.origin.replace(/^http/, 'ws') + path;

const STALE_MS = 3000;       // the backend sends 5 messages per second
const STOP_TIMEOUT_MS = 6000;
const OK_NOTICE_MS = 10000;  // failures stay until the next attempt

// ---- supply ----
let last = null, lastAt = 0, setpoints = null;
let offSeen = false;         // output reported off since the last confirmed stop
let onState = () => {};

// Calls back with { ready, last, setpoints } on every message and every second.
export function watchSupply(callback) {
  onState = callback;
  connect();
  setInterval(render, 1000);
}

function connect() {
  const ws = new WebSocket(wsUrl('/api/ws/measurements'));
  ws.onmessage = e => {
    last = JSON.parse(e.data);
    lastAt = performance.now();
    if (!last.device_connected) setpoints = null;
    else if (last.setpoints) setpoints = last.setpoints;
    render();
  };
  ws.onclose = () => setTimeout(connect, 2000);
}

function render() {
  const online = last !== null && performance.now() - lastAt < STALE_MS;
  const ready = online && last.device_connected;
  // Old readings are never left on screen as if they were current.
  if (!online) setpoints = null;

  $('link').dataset.ok = ready;
  $('link-text').textContent = ready ? 'Fuente conectada'
    : online ? 'La fuente no responde: apagada o sin USB' : 'Sin conexión con el laboratorio';

  const fault = ready && (last.ovp_fault ? 'sobretensión' : last.ocp_fault ? 'sobrecorriente' : last.otp_fault ? 'temperatura' : '');
  const [kind, text] = !ready || !setpoints ? ['', 'Sin datos']
    : fault ? ['bad', 'Protección: ' + fault]
    : setpoints.output ? ['on', 'Salida encendida'] : ['', 'Salida apagada'];
  $('out').dataset.kind = kind;
  $('out').textContent = text;

  // Drop the "output is off" notice once someone turns it back on.
  if (setpoints && !setpoints.output) offSeen = true;
  else if (setpoints && offSeen && $('notice').dataset.kind === 'ok') $('notice').hidden = true;

  onState({ ready, last, setpoints });
}

// ---- stop button ----
// Always enabled, even with no connection: it must never look unavailable, and
// it only reports success when the supply itself answers that it is off.
let attempt = 0;
$('stop').onclick = async () => {
  const mine = ++attempt;
  $('stop-text').textContent = 'Parando…';
  let off = false;
  try {
    const r = await fetch('/api/stop', { method: 'POST', signal: AbortSignal.timeout(STOP_TIMEOUT_MS) });
    off = r.ok && (await r.json()).output === false;
  } catch { /* reported below as not confirmed */ }
  if (mine !== attempt) return;
  $('stop-text').textContent = 'Parar';
  offSeen = false;
  $('notice').hidden = false;
  $('notice').dataset.kind = off ? 'ok' : 'bad';
  $('notice').textContent = off
    ? `Salida apagada a las ${new Date().toLocaleTimeString('es-ES')}, confirmado por la fuente.`
    : 'No se ha podido confirmar la parada. Apaga la fuente con su propio botón.';
  if (off) setTimeout(() => { if (mine === attempt) $('notice').hidden = true; }, OK_NOTICE_MS);
};

// ---- camera ----
let camera = null, camTime = 0, camMovedAt = 0;
const startedAt = performance.now();

async function loadCamera(n = 0) {
  try {
    const { VideoRTC } = await import(`/camara/video-rtc.js?n=${n}`);
    customElements.define('lab-camera', class extends VideoRTC {
      oninit() {
        super.oninit();
        this.video.controls = false;
        this.video.muted = true;
      }
    });
    camera = document.createElement('lab-camera');
    camera.mode = 'mse';
    camera.media = 'video';
    camera.src = wsUrl('/camara/api/ws?src=tapo_c210');
    $('view').prepend(camera);
  } catch {
    setTimeout(loadCamera, 10000, n + 1);
  }
}

// A frozen picture is covered: on a remote bench it must not pass for live.
export function startCamera({ short = false } = {}) {
  loadCamera();
  setInterval(() => {
    const now = performance.now(), t = camera?.video?.currentTime ?? 0;
    if (t !== camTime) { camTime = t; camMovedAt = now; }
    const live = camMovedAt > 0 && now - camMovedAt < 4000;
    $('cover').hidden = live;
    if ($('cam-state')) $('cam-state').textContent = live ? 'En directo' : '';
    if (!live) $('cover').textContent = short ? 'Sin imagen' : now - startedAt < 10000
      ? 'Conectando con la cámara…' : 'Sin imagen de la cámara. Reintentando…';
  }, 1000);
}
