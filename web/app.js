"use strict";
/* Sổ Vườn web app: one file, no build step. Works offline: reads come from the last copy saved on the phone,
   writes go to an outbox and are sent when signal returns. Every write carries a client_id made on the phone,
   so sending it twice never creates two records on the server. Cached data and queued writes belong to the
   user who made them: logging out clears the cache, and another user's queued writes are never sent. */

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const fmt = (x, d = 0) => Number(x || 0).toLocaleString("vi-VN", { maximumFractionDigits: d });
const uuid = () => (crypto.randomUUID ? crypto.randomUUID() : "id-" + Date.now() + "-" + Math.random().toString(16).slice(2));
const ACC_GOOD = 10, ACC_MAX = 15, POLY_HA = 4;
const GRADES = ["R1 S18", "R1 S16", "R2 S13", "R1 S18 đánh bóng ướt"];
const EU = [["DE", "Đức"], ["IT", "Ý"], ["BE", "Bỉ"], ["ES", "Tây Ban Nha"], ["NL", "Hà Lan"], ["FR", "Pháp"], ["PL", "Ba Lan"], ["PT", "Bồ Đào Nha"], ["AT", "Áo"], ["GR", "Hy Lạp"], ["SE", "Thụy Điển"], ["DK", "Đan Mạch"], ["FI", "Phần Lan"], ["IE", "Ireland"], ["CZ", "Séc"], ["SK", "Slovakia"], ["SI", "Slovenia"], ["HR", "Croatia"], ["HU", "Hungary"], ["RO", "Romania"], ["BG", "Bulgaria"], ["LT", "Litva"], ["LV", "Latvia"], ["EE", "Estonia"], ["LU", "Luxembourg"], ["MT", "Malta"], ["CY", "Síp"]];

function season(d = new Date()) {
  // Robusta season in the Central Highlands runs from about October to September
  const y = d.getFullYear(), start = d.getMonth() >= 9 ? y : y - 1;
  return `${start}/${String((start + 1) % 100).padStart(2, "0")}`;
}
const SEASON = season();
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };

/* ---------- local storage (may be unavailable: never let it break the app) ---------- */
const ls = {
  get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* storage full or blocked */ } },
  del(k) { try { localStorage.removeItem(k); } catch { /* ignore */ } },
  clearCache() { try { for (let i = localStorage.length - 1; i >= 0; i--) { const k = localStorage.key(i); if (k && k.startsWith("sv_cache:")) localStorage.removeItem(k); } } catch { /* ignore */ } },
};

/* ---------- state ---------- */
const S = { token: ls.get("sv_token", null), user: ls.get("sv_user", null), tab: null, acting: null, draft: null, sel: null, gps: null, scan: null, toast: "", notice: ls.get("sv_notice", null), d: {} };

/* ---------- API with offline cache and outbox ---------- */
const QUEUEABLE = [/^\/api\/plots$/, /^\/api\/harvests$/, /^\/api\/tickets$/, /^\/api\/receipts$/, /^\/api\/households$/, /^\/api\/households\/[^/]+\/consent$/, /^\/api\/households\/[^/]+\/requests$/];
const outbox = () => ls.get("sv_outbox", []);
const mine = () => outbox().filter((x) => x.uid === S.user?.id);
const cacheKey = (path) => `sv_cache:${S.user?.id ?? "-"}:${path}`;
async function api(path, { method = "GET", body, raw = false } = {}) {
  const opts = { method, headers: { "Content-Type": "application/json" } };
  if (S.token) opts.headers.Authorization = "Bearer " + S.token;
  if (body) opts.body = JSON.stringify(body);
  let res;
  try { res = await fetch(path, opts); } catch {
    if (method === "GET") { const c = ls.get(cacheKey(path)); if (c !== undefined) return c; throw new Error("Mất sóng và chưa có dữ liệu lưu sẵn trên máy."); }
    if (QUEUEABLE.some((r) => r.test(path))) { ls.set("sv_outbox", [...outbox(), { path, body, uid: S.user?.id }]); renderNet(); return { queued: true }; }
    throw new Error("Mất sóng. Thử lại khi có sóng.");
  }
  const isJson = (res.headers.get("content-type") || "").includes("json");
  const data = isJson ? await res.json() : await res.text();
  if (!res.ok) {
    if (res.status === 401 && path !== "/api/login") dropSession();
    const err = new Error(typeof data.detail === "string" ? data.detail : "Máy chủ báo lỗi " + res.status);
    err.status = res.status; err.data = data; throw err;
  }
  if (method === "GET" && !raw) ls.set(cacheKey(path), data);
  return raw ? { data, headers: res.headers } : data;
}
let flushing = false;
async function flush() {
  if (flushing || !S.token || !S.user) return;
  flushing = true;
  try {
    for (;;) {
      const box = outbox(), i = box.findIndex((x) => x.uid === S.user.id);
      if (i < 0) break;
      const item = box[i];
      try { await api(item.path, { method: "POST", body: item.body }); }
      catch (e) {
        if (!e.status) break; // still offline
        ls.set("sv_outbox_errors", [...ls.get("sv_outbox_errors", []), { path: item.path, error: e.message, at: new Date().toISOString() }]);
      }
      ls.set("sv_outbox", outbox().filter((x) => x !== item && JSON.stringify(x) !== JSON.stringify(item)));
    }
  } finally { flushing = false; renderNet(); }
}
window.addEventListener("online", () => { flush().then(load); });
window.addEventListener("offline", renderNet);
setInterval(flush, 20000);

function saveFile(text, name, type = "application/json") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a"); a.href = url; a.download = name; document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

/* ---------- geometry helpers for instant feedback (the server re-checks with the full rules) ---------- */
const mx = (lat) => 111320 * Math.cos((lat * Math.PI) / 180), MY = 110574;
function areaHa(pts) {
  if (pts.length < 3) return 0;
  const la = pts[0][1], p = pts.map(([lo, l]) => [lo * mx(la), l * MY]);
  let s = 0; for (let i = 0; i < p.length; i++) { const [a, b] = p[i], [c, d] = p[(i + 1) % p.length]; s += a * d - c * b; }
  return Math.abs(s) / 2 / 1e4;
}
const cross = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
const segX = (p1, p2, p3, p4) => { const d1 = cross(p3, p4, p1), d2 = cross(p3, p4, p2), d3 = cross(p1, p2, p3), d4 = cross(p1, p2, p4); return ((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0)) && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0)); };
function selfX(p) { const n = p.length; for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) { if (j - i <= 1 || (i === 0 && j === n - 1)) continue; if (segX(p[i], p[(i + 1) % n], p[j], p[(j + 1) % n])) return true; } return false; }
const decimals = (t) => (String(t).split(".")[1] || "").length;
function quickChecks(d) {
  const out = [], add = (l, m, c) => out.push({ level: l, message: m, code: c });
  if (!d.pts.length) { add("bad", "Chưa có vị trí thửa.", "NO_GEOMETRY"); return out; }
  if (d.source === "import" && (decimals(d.rawLat) < 5 || decimals(d.rawLon) < 5)) add("bad", "Tọa độ thiếu số sau dấu phẩy. Đo lại tại vườn.", "PRECISION_LOW");
  if (d.pts.some(([lo, la]) => la < 8.2 || la > 23.4 || lo < 102.1 || lo > 109.5)) add("bad", "Vị trí nằm ngoài Việt Nam: có thể bị đảo kinh độ và vĩ độ.", "OUTSIDE_VN");
  if (d.acc != null && d.acc > ACC_MAX) add("warn", `GPS sai số ${fmt(d.acc)} m. Đứng yên thêm nửa phút rồi lấy lại.`, "GPS_ACCURACY");
  if (d.geom === "Point" && +d.decl >= POLY_HA) add("bad", "Thửa từ 4 ha trở lên phải đi quanh vườn để vẽ đa giác.", "POLYGON_REQUIRED");
  if (d.geom === "Polygon") {
    if (d.pts.length < 3) add("bad", "Cần ít nhất 3 góc.", "TOO_FEW_VERTICES");
    else if (selfX(d.pts)) add("bad", "Ranh giới tự cắt nhau. Đi lại quanh vườn theo một chiều.", "SELF_INTERSECTION");
  }
  if (!d.docType || !d.docNo) add("warn", "Chưa có giấy tờ quyền sử dụng đất hoặc hợp đồng thuê.", "LAND_DOCUMENT_MISSING");
  return out;
}

/* ---------- GPS: only while the user is measuring a plot; nothing runs in the background ---------- */
function startPointFix() {
  if (!("geolocation" in navigator)) { toast("Máy này không có định vị. Dùng ô nhập tọa độ tay."); return; }
  const g = (S.gps = { readings: [], started: Date.now(), id: null });
  g.id = navigator.geolocation.watchPosition((pos) => {
    const { longitude: lon, latitude: lat, accuracy: acc } = pos.coords;
    g.readings.push({ lon, lat, acc });
    const good = g.readings.filter((r) => r.acc <= ACC_GOOD).length;
    const live = $("#gpslive");
    if (live) live.innerHTML = `<b>${fmt(Math.min(...g.readings.map((r) => r.acc)))} m</b>sai số tốt nhất · ${g.readings.length} lần đo · ${Math.round((Date.now() - g.started) / 1000)} giây`;
    if (good >= 5 || Date.now() - g.started > 30000) stopPointFix();
  }, (err) => { stopPointFix(); toast(err.code === 1 ? "Bạn chưa cho phép định vị. Mở cài đặt trình duyệt để bật." : "Chưa lấy được vị trí. Ra chỗ thoáng rồi thử lại."); },
  { enableHighAccuracy: true, maximumAge: 0, timeout: 30000 });
  render();
}
function stopPointFix() {
  const g = S.gps; if (!g) return;
  navigator.geolocation.clearWatch(g.id); S.gps = null;
  if (!g.readings.length) { render(); return; }
  const best = Math.min(...g.readings.map((r) => r.acc)), use = g.readings.filter((r) => r.acc <= best * 1.5);
  const w = use.map((r) => 1 / (r.acc * r.acc)), sw = w.reduce((a, b) => a + b, 0);
  const lon = use.reduce((a, r, i) => a + r.lon * w[i], 0) / sw, lat = use.reduce((a, r, i) => a + r.lat * w[i], 0) / sw;
  Object.assign(S.draft, { pts: [[+lon.toFixed(7), +lat.toFixed(7)]], acc: Math.round(best * 10) / 10, source: "gps" });
  render();
}
function addCorner() {
  if (!("geolocation" in navigator)) { toast("Máy này không có định vị."); return; }
  toast("Đang lấy vị trí góc này…");
  navigator.geolocation.getCurrentPosition((pos) => {
    const { longitude: lon, latitude: lat, accuracy: acc } = pos.coords;
    S.draft.pts.push([+lon.toFixed(7), +lat.toFixed(7)]); S.draft.acc = Math.max(S.draft.acc || 0, Math.round(acc)); S.draft.source = "gps";
    S.toast = ""; render();
  }, () => toast("Chưa lấy được vị trí góc. Đứng yên rồi thử lại."), { enableHighAccuracy: true, maximumAge: 0, timeout: 20000 });
}

/* ---------- QR scan (camera where the browser supports it) ---------- */
async function startScan() {
  if (!("BarcodeDetector" in window) || !navigator.mediaDevices) { toast("Máy này chưa quét được bằng camera. Nhập mã tay."); return; }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
    const det = new BarcodeDetector({ formats: ["qr_code"] });
    S.scan = { stream, det }; render();
    const v = $("#cam"); v.srcObject = stream; await v.play();
    const tick = async () => {
      if (!S.scan) return;
      try { const codes = await det.detect(v); const hit = codes.map((c) => c.rawValue.trim().toUpperCase()).find((c) => /^SV-[A-Z0-9]{4}$/.test(c)); if (hit) { stopScan(); openTicket(hit); return; } } catch { /* frame not ready */ }
      setTimeout(tick, 350);
    };
    tick();
  } catch { toast("Không mở được camera. Nhập mã tay."); stopScan(); }
}
function stopScan() { if (S.scan) { S.scan.stream.getTracks().forEach((t) => t.stop()); S.scan = null; render(); } }

/* ---------- small renderers ---------- */
const msgs = (iss) => (iss && iss.length ? iss.map((i) => `<div class="msg ${i.level}">${esc(i.message)}${i.code ? `<small>${esc(i.code)}</small>` : ""}</div>`).join("") : '<div class="msg ok">Không có lỗi.</div>');
const chip = (iss) => (iss.some((i) => i.level === "bad") ? '<span class="chip bad">Cần sửa</span>' : iss.length ? '<span class="chip warn">Có lưu ý</span>' : '<span class="chip ok">Đạt</span>');
const g7 = (groups) => `<div class="g7">${groups.map((g) => `<div class="${g.ok ? "" : "bad"}"><b>${esc(g.group)}</b><span>${esc(g.ok ? g.summary : g.problems.join("; "))}</span></div>`).join("")}</div>`;
const STATUS = { open: ["Chờ trả lời", "warn"], responded: ["Đang xử lý", "warn"], done: ["Xong", "ok"], refused: ["Từ chối", "bad"] };
function sketch(geom, pts) {
  if (!pts.length) return '<svg class="sketch" viewBox="0 0 300 160"><text x="150" y="85" text-anchor="middle" font-size="14" fill="currentColor">Chưa có vị trí</text></svg>';
  const la = pts[0][1], xy = pts.map(([lo, l]) => [lo * mx(la), l * MY]);
  const xs = xy.map((p) => p[0]), ys = xy.map((p) => p[1]), w = Math.max(...xs) - Math.min(...xs) || 1, h = Math.max(...ys) - Math.min(...ys) || 1, k = Math.min(260 / w, 120 / h);
  const P = xy.map(([x, y]) => [20 + (x - Math.min(...xs)) * k, 140 - (y - Math.min(...ys)) * k]);
  if (geom === "Point" || pts.length === 1) return `<svg class="sketch" viewBox="0 0 300 160"><circle cx="150" cy="80" r="8" fill="#c2332a"/><text x="150" y="110" text-anchor="middle" font-size="13" fill="currentColor">${pts[0][1].toFixed(6)}, ${pts[0][0].toFixed(6)}</text></svg>`;
  return `<svg class="sketch" viewBox="0 0 300 160"><polygon points="${P.map((p) => p.join(",")).join(" ")}" fill="#c2332a33" stroke="#c2332a" stroke-width="2"/>${P.map(([x, y], i) => `<circle cx="${x}" cy="${y}" r="4" fill="#c2332a"/><text x="${x + 5}" y="${y - 5}" font-size="11" fill="currentColor">${i + 1}</text>`).join("")}<text x="290" y="154" text-anchor="end" font-size="11" fill="currentColor">ngang khoảng ${fmt(w)} m</text></svg>`;
}
function qr(text) { try { const q = qrcode(0, "M"); q.addData(text); q.make(); return q.createSvgTag(6, 2); } catch { return `<div class="code">${esc(text)}</div>`; } }
function toast(m) { S.toast = m; renderToast(); clearTimeout(toast.t); toast.t = setTimeout(() => { S.toast = ""; renderToast(); }, 3500); }
function renderToast() { let el = $("#toast"); if (!S.toast) { if (el) el.remove(); return; } if (!el) { el = document.createElement("div"); el.id = "toast"; el.className = "toast"; el.setAttribute("role", "status"); document.body.append(el); } el.textContent = S.toast; }
function renderNet() { const el = $("#net"); if (!el) return; const n = mine().length, on = navigator.onLine; el.className = "net" + (on ? "" : " off"); el.textContent = (on ? "Có sóng" : "Mất sóng") + (n ? ` · chờ gửi ${n}` : ""); }
const noticeHtml = (n) => (n ? n.sections.map((s) => `<h3>${esc(s.heading)}</h3><p>${esc(s.body)}</p>`).join("") + `<p class="small">Bản ${esc(n.version)} · mã kiểm tra ${esc(n.sha256.slice(0, 12))}</p>` : '<p class="small">Chưa tải được thông báo. Mở lại khi có sóng.</p>');

/* ---------- data loading ---------- */
const role = () => (S.acting ? "farmer" : S.user?.role);
const hid = () => (S.user?.role === "farmer" ? S.user.household_id : S.acting?.id);
const q = (path) => (S.user?.role === "farmer" ? path : `${path}?household_id=${encodeURIComponent(hid())}`);
async function loadNotice() { try { S.notice = await api("/api/privacy/notice"); ls.set("sv_notice", S.notice); } catch { /* keep the saved copy */ } }
async function load() {
  if (!S.token) { if (!S.notice) await loadNotice(); return render(); }
  const r = role();
  if (!S.tab || !TABS[r].some(([k]) => k === S.tab)) S.tab = TABS[r][0][0];
  try {
    const t = S.tab;
    if (r === "farmer") {
      S.d.plots = await api(q("/api/plots"));
      if (t === "harv") S.d.harv = await api(q("/api/harvests"));
      if (t === "sell") S.d.tickets = await api(q("/api/tickets"));
      if (t === "me") {
        await loadNotice();
        S.d.hh = S.user.role === "farmer" ? (await api("/api/me")).household : (await api("/api/households")).find((h) => h.id === hid());
        S.d.log = await api(`/api/households/${hid()}/access-log`).catch(() => []);
        S.d.reqs = await api(`/api/households/${hid()}/requests`).catch(() => []);
      }
    } else if (r === "agent") {
      if (t === "intake") S.d.open = await api("/api/tickets?status=open");
      if (t === "assist") S.d.households = await api("/api/households");
      if (t === "recs") S.d.recs = await api("/api/receipts");
    } else if (r === "exporter") {
      if (t === "lot") { S.d.recs = await api("/api/receipts"); S.d.lots = await api("/api/lots"); }
      if (t === "proc") { S.d.lots = await api("/api/lots"); S.d.batches = await api("/api/batches"); }
      if (t === "ship") { S.d.batches = await api("/api/batches"); S.d.ships = await api("/api/shipments"); }
      if (t === "data") { S.d.reg = await api("/api/privacy/register"); S.d.reqs = await api("/api/requests"); }
      if (t === "cover") S.d.cover = await api("/api/coverage");
    }
  } catch (e) { toast(e.message); }
  render();
}

/* ---------- views ---------- */
const TABS = {
  farmer: [["plots", "Vườn"], ["harv", "Thu hoạch"], ["sell", "Bán"], ["me", "Hồ sơ"]],
  agent: [["intake", "Nhận hàng"], ["assist", "Nhập thay hộ"], ["recs", "Đã nhận"]],
  exporter: [["lot", "Lô"], ["proc", "Chế biến"], ["ship", "Xuất hàng"], ["data", "Dữ liệu"], ["cover", "Độ phủ"]],
};

function viewLogin() {
  return `<div class="hd"><b>Sổ Vườn</b><small>Hồ sơ EUDR cho vườn cà phê</small></div><main>
  <form id="login"><label class="f">Số điện thoại<input id="l_phone" inputmode="tel" autocomplete="username" required></label>
  <label class="f">Mã PIN<input id="l_pin" type="password" inputmode="numeric" autocomplete="current-password" required></label>
  <button class="big">Đăng nhập</button></form>
  <details class="notice"><summary>Thông báo xử lý dữ liệu cá nhân</summary>${noticeHtml(S.notice)}</details>
  <p class="small">Tài khoản mẫu khi chạy bản demo: nông hộ 0905555101 / 1111, đại lý 0905555201 / 2222, doanh nghiệp 0905555301 / 3333.</p></main>`;
}

function viewPlotDraft() {
  const d = S.draft, iss = quickChecks(d), area = d.geom === "Polygon" ? areaHa(d.pts) : 0;
  return `<h2>Thêm thửa</h2>
  <div class="seg2"><button data-act="mode" data-v="Point" aria-pressed="${d.geom === "Point"}">Vườn dưới 4 ha<br><small>đứng giữa vườn</small></button><button data-act="mode" data-v="Polygon" aria-pressed="${d.geom === "Polygon"}">Vườn từ 4 ha<br><small>đi quanh vườn</small></button></div>
  ${sketch(d.geom, d.pts)}
  ${d.geom === "Point"
    ? (S.gps ? `<div class="gps" id="gpslive"><b>…</b>Đang đo. Đứng yên giữa vườn.</div><button class="big alt" data-act="stopgps">Dừng đo</button>`
      : `<button class="big" data-act="gps">${d.pts.length ? "Đo lại vị trí" : "Lấy vị trí (đứng giữa vườn)"}</button>${d.acc != null ? `<p class="small">Sai số ${fmt(d.acc)} m.</p>` : ""}`)
    : `<p class="small">Đi tới từng góc vườn theo một chiều, tới mỗi góc bấm nút. Đa giác tự khép lại.</p><button class="big" data-act="corner">Thêm góc ở chỗ đang đứng (${d.pts.length})</button><div class="row2"><button class="big alt" data-act="undo" ${d.pts.length ? "" : "disabled"}>Xóa góc cuối</button><button class="big alt" data-act="clear" ${d.pts.length ? "" : "disabled"}>Đo lại từ đầu</button></div>${d.pts.length > 2 ? `<p class="small">Diện tích đo được khoảng ${fmt(area, 2)} ha.</p>` : ""}`}
  <p class="small">Chỉ lưu vị trí của thửa đất. Ứng dụng không theo dõi bạn khi bạn không đo.</p>
  <details><summary class="small">Không có GPS? Nhập tọa độ tay</summary><div class="row2"><label class="f">Vĩ độ<input id="m_lat" inputmode="decimal" placeholder="12.705842"></label><label class="f">Kinh độ<input id="m_lon" inputmode="decimal" placeholder="108.044613"></label></div><button class="big alt" data-act="manual">Dùng tọa độ này</button></details>
  <label class="f">Tên thửa<input id="d_name" value="${esc(d.name)}" placeholder="Ví dụ: Rẫy suối"></label>
  <label class="f">Diện tích theo giấy tờ (ha)<input id="d_decl" type="number" step="0.1" min="0" inputmode="decimal" value="${esc(d.decl)}"></label>
  <label class="f">Giấy tờ đất<select id="d_doct"><option value="">Chưa có</option>${["Giấy chứng nhận QSDĐ", "Hợp đồng thuê đất", "Giấy tờ khác"].map((o) => `<option ${o === d.docType ? "selected" : ""}>${o}</option>`).join("")}</select></label>
  <label class="f">Số giấy tờ<input id="d_docn" value="${esc(d.docNo)}"></label>
  <div id="chk">${msgs(iss)}</div>
  <div class="row2"><button class="big alt" data-act="cancel">Hủy</button><button class="big" data-act="save" ${d.pts.length ? "" : "disabled"}>Lưu thửa</button></div>`;
}

function viewProfile() {
  const h = S.d.hh || {}, rec = h.consent_record, n = S.notice;
  const state = h.deidentified ? "Dữ liệu đã xóa." : h.restricted ? `Đã hạn chế xử lý: chỉ lưu, không dùng thêm${h.delete_after && h.delete_after.match(/^\d/) ? `; tự xóa sau ${esc(h.delete_after)}` : ""}.` : h.consent ? `Đang đồng ý chia sẻ (bản ${esc(rec?.notice_version)}, ${esc(rec?.at)}).` : "Chưa đồng ý chia sẻ. Cà phê của hộ chưa vào được dòng hàng đi châu Âu.";
  const reqs = (S.d.reqs || []).map((r) => `<div class="card"><b>${esc(r.label)}</b> <span class="chip ${STATUS[r.status][1]}">${STATUS[r.status][0]}</span><div class="meta">${esc(r.id)} · gửi ${esc(r.created_at)}${["open", "responded"].includes(r.status) ? ` · trả lời trước ${esc(r.respond_by)} · xong trước ${esc(r.due_by)}` : ""}</div>${r.detail ? `<div class="meta">“${esc(r.detail)}”</div>` : ""}${r.outcome ? `<div class="msg ok">${esc(r.outcome)}</div>` : ""}</div>`).join("");
  return `<h2>Hồ sơ</h2><div class="card"><b>${esc(h.name)}</b><div class="meta">${esc(h.commune)}, ${esc(h.province)} · mã hộ ${esc(h.id)}</div></div>
  <h2>Chia sẻ dữ liệu</h2><div class="msg ${h.consent && !h.restricted ? "ok" : "warn"}" id="cstate">${state}</div>
  <details class="notice" ${h.consent ? "" : "open"}><summary>Đọc thông báo xử lý dữ liệu${n ? ` (bản ${esc(n.version)})` : ""}</summary>${noticeHtml(n)}</details>
  ${S.acting ? `<p class="small">Đại lý ghi nhận thay: chỉ bấm khi hộ đã nghe đọc thông báo và ký phiếu giấy.</p><div class="row2"><label class="f">Hình thức<select id="c_method"><option value="paper">Phiếu giấy đã ký</option><option value="call">Cuộc gọi ghi âm</option></select></label><label class="f">Số phiếu / mã ghi âm<input id="c_ref" placeholder="PG-0001"></label></div>` : ""}
  <div class="row2"><button class="big" data-act="consent" data-v="1" ${n && !h.deidentified && !(h.consent && rec?.notice_version === n.version) ? "" : "disabled"}>Tôi đồng ý</button><button class="big alt" data-act="consent" data-v="0" ${h.consent ? "" : "disabled"}>${h.consent ? "Rút lại đồng ý" : "Không đồng ý"}</button></div>
  <h2>Quyền của tôi</h2>
  ${S.acting ? "" : '<button class="big alt" data-act="export">Tải toàn bộ dữ liệu của tôi</button>'}
  <label class="f">Yêu cầu<select id="rq_kind"><option value="correct">Sửa dữ liệu</option><option value="restrict">Hạn chế xử lý (chỉ lưu, không dùng)</option><option value="object">Phản đối xử lý</option><option value="delete">Xóa dữ liệu</option></select></label>
  <label class="f">Nội dung<textarea id="rq_detail" rows="2" placeholder="Ví dụ: diện tích Rẫy suối là 1,2 ha, không phải 0,8 ha"></textarea></label>
  <button class="big alt" data-act="request">Gửi yêu cầu</button>
  <p class="small">Công ty trả lời trong 2 ngày làm việc. Xem, sửa xong trong 10 ngày; hạn chế, phản đối trong 15 ngày; xóa trong 20 ngày.</p>
  ${reqs}
  <h2>Ai đã xem dữ liệu của tôi</h2>${(S.d.log || []).map((a) => `<div class="card"><div class="meta">${esc(a.at)} · ${esc(a.display_name)} · ${esc(a.action)}</div></div>`).join("") || '<p class="small">Chưa có ai xem.</p>'}
  ${S.acting ? "" : '<button class="big alt" data-act="logout">Đăng xuất</button>'}`;
}

function viewFarmer() {
  const t = S.tab, plots = S.d.plots || [];
  if (S.draft) return viewPlotDraft();
  if (t === "plots") {
    return `<h2>Vườn của tôi</h2>` + (plots.map((p) => `<button class="card" data-act="plot" data-id="${esc(p.id)}"><b>${esc(p.name)}</b> <span class="meta">${esc(p.id)}</span><div class="meta">${p.geom_type === "Polygon" ? `Đa giác ${fmt(p.area_ha, 2)} ha` : `Một điểm · khai ${fmt(p.declared_ha, 1)} ha`}${p.gps_accuracy_m != null ? ` · sai số ${fmt(p.gps_accuracy_m)} m` : ""}</div>${chip(p.issues)}${S.sel === p.id ? sketch(p.geom_type, p.geom_type === "Point" ? [p.coordinates] : p.coordinates) + msgs(p.issues) : ""}</button>`).join("") || '<p class="small">Chưa có thửa nào.</p>') + '<button class="big" data-act="add">Thêm thửa</button>';
  }
  if (t === "harv") {
    const hv = S.d.harv || [];
    return `<h2>Thu hoạch</h2>${hv.map((x) => `<div class="card"><b>${esc(x.plot_name)}</b> <span class="meta">vụ ${esc(x.season)}</span><div class="meta">Hái từ ${esc(x.date_from)} đến ${esc(x.date_to)} · ước ${fmt(x.est_kg)} kg nhân</div></div>`).join("") || '<p class="small">Chưa ghi đợt hái nào.</p>'}
    <h2>Ghi đợt hái vụ ${SEASON}</h2><label class="f">Thửa<select id="h_plot">${plots.map((p) => `<option value="${esc(p.id)}">${esc(p.name)} (${esc(p.id)})</option>`).join("")}</select></label>
    <div class="row2"><label class="f">Từ ngày<input id="h_from" type="date" value="${today()}"></label><label class="f">Đến ngày<input id="h_to" type="date" value="${today()}"></label></div>
    <label class="f">Ước khối lượng nhân (kg)<input id="h_kg" type="number" min="0" inputmode="numeric"></label><button class="big" data-act="harv" ${plots.length ? "" : "disabled"}>Lưu đợt hái</button>`;
  }
  if (t === "sell") {
    const tk = (S.d.tickets || []).find((x) => x.code === S.sel);
    if (tk) return `<h2>Phiếu ${esc(tk.code)}</h2><div class="card"><div class="meta">${fmt(tk.kg)} kg · vụ ${esc(tk.season)} · ${tk.plots.map((p) => esc(p.name)).join(", ")} · ${tk.status === "open" ? "chờ đại lý nhận" : "đã nhận"}</div><div class="qr">${qr(tk.code)}</div><div class="code">${esc(tk.code)}</div>${msgs(tk.issues)}</div><button class="big alt" data-act="back">Quay lại</button>`;
    return `<h2>Bán cà phê</h2><p class="small">Chọn thửa đã hái cho chuyến hàng này:</p>${plots.map((p, i) => `<label class="ck"><input type="checkbox" class="s_pl" value="${esc(p.id)}" ${i === 0 ? "checked" : ""}><span>${esc(p.name)} <span class="meta">${esc(p.id)}</span></span></label>`).join("")}
    <label class="f">Khối lượng nhân (kg)<input id="s_kg" type="number" min="1" inputmode="numeric"></label><button class="big" data-act="ticket" ${plots.length ? "" : "disabled"}>Tạo phiếu bán</button>
    ${(S.d.tickets || []).map((x) => `<button class="card" data-act="ticketopen" data-id="${esc(x.code)}"><b>${esc(x.code)}</b><div class="meta">${fmt(x.kg)} kg · ${esc(x.created_at)} · ${x.status === "open" ? "chờ nhận" : "đã nhận"}</div></button>`).join("")}`;
  }
  return viewProfile();
}

function viewAgent() {
  const t = S.tab;
  if (t === "intake") {
    if (S.scan) return `<h2>Quét mã phiếu</h2><video id="cam" playsinline muted></video><button class="big alt" data-act="stopscan">Dừng quét</button>`;
    const tk = S.d.ticket;
    if (tk) {
      const bad = tk.issues.some((i) => i.level === "bad");
      return `<h2>Phiếu ${esc(tk.code)}</h2><div class="card"><b>${esc(tk.household_name)}</b><div class="meta">${tk.plots.map((p) => `${esc(p.name)} (${esc(p.id)})`).join(", ")} · vụ ${esc(tk.season)} · hộ khai ${fmt(tk.kg)} kg</div></div>${msgs(tk.issues)}
      <div class="row2"><label class="f">Cân thực nhận (kg)<input id="r_kg" type="number" inputmode="decimal" value="${tk.kg}"></label><label class="f">Độ ẩm (%)<input id="r_m" type="number" step="0.1" inputmode="decimal"></label></div>
      <button class="big" data-act="receive" ${tk.status === "open" ? "" : "disabled"}>${tk.status !== "open" ? "Phiếu đã nhận" : bad ? "Nhận vào dòng thường (không đi EU)" : "Nhận hàng"}</button><button class="big alt" data-act="back">Quay lại</button>`;
    }
    return `<h2>Nhận hàng</h2><button class="big" data-act="scan">Quét mã bằng camera</button>
    <form id="lookup" class="row2"><label class="f">Hoặc nhập mã<input id="code" placeholder="SV-XXXX" autocapitalize="characters"></label><button class="big alt" style="align-self:end">Tìm</button></form>
    <h2>Phiếu đang chờ</h2>${(S.d.open || []).map((x) => `<button class="card" data-act="openticket" data-id="${esc(x.code)}"><b>${esc(x.code)}</b><div class="meta">${esc(x.household_name)} · ${fmt(x.kg)} kg · ${esc(x.created_at)}</div>${x.issues.some((i) => i.level === "bad") ? '<span class="chip bad">Không đủ điều kiện EU</span>' : '<span class="chip ok">Đủ hồ sơ</span>'}</button>`).join("") || '<p class="small">Không có phiếu chờ.</p>'}`;
  }
  if (t === "assist") {
    return `<h2>Nhập thay cho hộ</h2><p class="small">Chỉ hiện các hộ do đại lý của bạn đăng ký.</p>${(S.d.households || []).map((h) => `<button class="card" data-act="assist" data-id="${esc(h.id)}"><b>${esc(h.name)}</b><div class="meta">${esc(h.commune)} · ${h.plots} thửa · ${h.restricted ? "đã hạn chế xử lý" : h.consent ? "đã đồng ý chia sẻ" : "chưa đồng ý chia sẻ"}</div></button>`).join("")}
    <h2>Thêm hộ mới</h2><form id="newhh"><label class="f">Họ tên chủ hộ<input id="n_name" required></label><label class="f">Số điện thoại<input id="n_phone" inputmode="tel"></label><label class="f">Xã<input id="n_commune" required></label><label class="f">Tỉnh<input id="n_prov" value="Đắk Lắk" required></label><button class="big">Thêm hộ</button></form>`;
  }
  return `<h2>Phiếu đã nhận</h2>` + ((S.d.recs || []).map((r) => `<div class="card"><b>${esc(r.id)}</b> <span class="meta">${esc(r.ticket_code)}</span><div class="meta">${esc(r.household_name)} · ${fmt(r.kg)} kg${r.moisture != null ? ` · ẩm ${fmt(r.moisture, 1)}%` : ""} · ${esc(r.received_at)}</div>${r.eu_eligible ? '<span class="chip ok">Dòng EU</span>' : '<span class="chip n">Dòng thường</span>'}</div>`).join("") || '<p class="small">Chưa nhận phiếu nào.</p>');
}

/* ----- exporter ----- */
function viewLots() {
  const lot = (S.d.lots || []).find((l) => l.lot_id === S.sel);
  if (lot) {
    return `<h2>${esc(lot.lot_id)} · ${esc(lot.name)}</h2><p class="small">Lô nguyên liệu: ${fmt(lot.kg)} kg nhân xô mua từ ${lot.plot_ids.length} thửa.</p>${g7(lot.groups)}
    ${lot.batch_id ? `<div class="msg ok">Đã vào mẻ chế biến ${esc(lot.batch_id)}.</div>` : `<button class="big" data-act="toproc" ${lot.ok ? "" : "disabled"}>Đưa vào chế biến</button>`}
    <button class="big alt" data-act="back">Quay lại</button>`;
  }
  const free = (S.d.recs || []).filter((r) => r.eu_eligible && !r.lot_id);
  return `<h2>Tạo lô nguyên liệu EU</h2><p class="small">Gom phiếu dòng EU đã nhận ở đại lý. Lô phải đạt đủ 7 nhóm mới được đưa vào chế biến.</p>${free.map((r) => `<label class="ck"><input type="checkbox" class="lotpick" value="${esc(r.id)}"><span><b>${esc(r.id)}</b> · ${esc(r.household_name)} · ${fmt(r.kg)} kg</span></label>`).join("") || '<p class="small">Chưa có phiếu dòng EU nào chưa vào lô.</p>'}
  <label class="f">Tên lô<input id="lot_name" value="Nguyên liệu ${today()}"></label><button class="big" data-act="mklot" ${free.length ? "" : "disabled"}>Tạo lô và kiểm 7 nhóm</button>
  <h2>Các lô</h2>${(S.d.lots || []).map((l) => `<button class="card" data-act="lotopen" data-id="${esc(l.lot_id)}"><b>${esc(l.lot_id)} · ${esc(l.name)}</b><div class="meta">${fmt(l.kg)} kg${l.batch_id ? ` · đã vào ${esc(l.batch_id)}` : ""}</div>${l.ok ? '<span class="chip ok">Đạt 7 nhóm</span>' : '<span class="chip bad">Chưa đạt</span>'}</button>`).join("") || '<p class="small">Chưa có lô nào.</p>'}`;
}

function pf() {
  // the batch form lives in state, so adding an output row or a re-render keeps what was typed
  if (!S.d.pf) {
    const lots = S.d.preLot ? [S.d.preLot] : [];
    const kg = (S.d.lots || []).filter((l) => lots.includes(l.lot_id)).reduce((a, l) => a + l.kg, 0);
    S.d.pf = { lots, name: `Mẻ ${today()}`, input: kg ? String(kg) : "", by: "0", rows: [{ grade: GRADES[0], kg: "" }, { grade: GRADES[2], kg: "" }] };
  }
  return S.d.pf;
}
function procSummary() {
  const f = pf(), picked = (S.d.lots || []).filter((l) => f.lots.includes(l.lot_id)).reduce((a, l) => a + l.kg, 0);
  const input = +f.input || 0, by = +f.by || 0, out = f.rows.reduce((a, o) => a + (+o.kg || 0), 0);
  const iss = [];
  if (input > picked * 1.005) iss.push({ level: "bad", message: `Cân vào ${fmt(input)} kg nhiều hơn ${fmt(picked)} kg đã mua: có hàng ngoài lẫn vào.` });
  if (input && out + by > input) iss.push({ level: "bad", message: `Hàng ra ${fmt(out + by)} kg nhiều hơn hàng vào ${fmt(input)} kg.` });
  else if (input && out && (out + by) / input < 0.95) iss.push({ level: "warn", message: `Hao hụt ${fmt((1 - (out + by) / input) * 100, 1)}%: cao hơn mức thường 5%.` });
  return `<div class="stat"><div><b>${fmt(picked)} kg</b>đã mua trong các lô chọn</div><div><b>${input && out ? fmt(((out + by) / input) * 100, 1) : 0}%</b>thu hồi (ra / vào)</div></div>${iss.length ? msgs(iss) : ""}`;
}
function viewProc() {
  const free = (S.d.lots || []).filter((l) => l.ok && !l.batch_id), f = pf();
  return `<h2>Mẻ chế biến mới</h2><p class="small">Chỉ nhận lô nguyên liệu đạt đủ 7 nhóm. Không được cân vào nhiều hơn đã mua, không được ra nhiều hơn vào.</p>
  ${free.map((l) => `<label class="ck"><input type="checkbox" class="bl_lot" value="${esc(l.lot_id)}" ${f.lots.includes(l.lot_id) ? "checked" : ""}><span><b>${esc(l.lot_id)}</b> · ${esc(l.name)} · ${fmt(l.kg)} kg</span></label>`).join("") || '<p class="small">Không còn lô nguyên liệu đạt 7 nhóm nào chưa chế biến.</p>'}
  <label class="f">Tên mẻ<input id="b_name" value="${esc(f.name)}"></label>
  <div class="row2"><label class="f">Cân vào nhà máy (kg)<input id="b_in" type="number" min="0" inputmode="decimal" value="${esc(f.input)}"></label><label class="f">Phụ phẩm (kg)<input id="b_by" type="number" min="0" inputmode="decimal" value="${esc(f.by)}"></label></div>
  <p class="small">Phụ phẩm: hạt vỡ, đen, tạp chất bán ngoài dòng EU.</p>
  <datalist id="grades">${GRADES.map((g) => `<option value="${esc(g)}">`).join("")}</datalist>
  ${f.rows.map((o, i) => `<div class="row2"><label class="f">Loại hàng ra ${i + 1}<input class="o_grade" list="grades" value="${esc(o.grade)}" data-i="${i}"></label><label class="f">Khối lượng (kg)<input class="o_kg" type="number" min="0" inputmode="decimal" value="${esc(o.kg)}" data-i="${i}"></label></div>`).join("")}
  <button class="big alt" data-act="addout">Thêm loại hàng ra</button>
  <div id="psum">${procSummary()}</div>
  <button class="big" data-act="mkbatch" ${free.length ? "" : "disabled"}>Tạo mẻ chế biến</button>
  <h2>Các mẻ</h2>${(S.d.batches || []).map((b) => `<div class="card"><b>${esc(b.id)} · ${esc(b.name)}</b><div class="meta">Từ ${b.lots.map(esc).join(", ")} · mua ${fmt(b.bought_kg)} kg · vào ${fmt(b.input_kg)} kg · thu hồi ${fmt(b.recovery * 100, 1)}%</div>${b.outputs.map((o) => `<div class="meta">${esc(o.grade)}: ${fmt(o.kg)} kg · còn ${fmt(o.available_kg)} kg chưa xuất</div>`).join("")}</div>`).join("") || '<p class="small">Chưa có mẻ nào.</p>'}`;
}

function viewShipDetail(s) {
  const c = s.check;
  return `<h2>${esc(s.id)} · ${esc(s.contract_no)}</h2>
  <div class="card"><b>${esc(s.importer_name)}</b> <span class="meta">${esc(s.importer_country)}</span><div class="meta">${esc(s.importer_address)} · ${esc(s.importer_email)}</div><div class="meta">${fmt(c.kg)} kg · ${s.items.map((i) => `${esc(i.batch_id)} ${esc(i.grade)} ${fmt(i.kg)} kg`).join(", ")}${s.container_no ? ` · cont ${esc(s.container_no)}` : ""}</div>${s.status === "shipped" ? `<span class="chip ok">Đã xuất ${esc(s.shipped_at)}</span><span class="chip n">Giữ hồ sơ đến ${esc(s.retain_until)}</span>` : '<span class="chip warn">Chưa xuất</span>'}</div>
  ${g7(c.groups)}
  <button class="big" data-act="gj" ${c.ok ? "" : "disabled"}>Gửi gói tọa độ cho nhà nhập khẩu</button>
  <p class="small">Gói chỉ có tọa độ, diện tích, xã, tỉnh của ${c.plot_ids.length} thửa; không có tên hộ. Mỗi lần gửi được ghi vào sổ chuyển dữ liệu ra nước ngoài${s.transfers ? ` (đã gửi ${s.transfers} lần, lần cuối ${esc(s.last_transfer)})` : ""}.</p>
  ${S.d.gj ? `<pre class="gj" id="gjtext">${esc(S.d.gj)}</pre><p class="small">SHA-256 ${esc(S.d.gjSha)}</p><div class="row2"><button class="big alt" data-act="copy">Chép</button><button class="big alt" data-act="savegj">Tải file</button></div>` : ""}
  <button class="big alt" data-act="dossier">Tải hồ sơ thông tin thẩm định</button>
  <h2>Mã tờ khai thẩm định (DDS)</h2><p class="small">Nhà nhập khẩu nộp tờ khai vào Hệ thống thông tin EUDR rồi gửi lại hai mã này.</p>
  <div class="row2"><label class="f">Số tham chiếu<input id="dds_ref" value="${esc(s.dds_reference || "")}"></label><label class="f">Số xác minh<input id="dds_ver" value="${esc(s.dds_verification || "")}"></label></div>
  <button class="big alt" data-act="dds">Lưu mã DDS</button>
  ${s.status === "shipped" ? "" : `<button class="big" data-act="shipit" ${c.ok ? "" : "disabled"}>Đánh dấu đã xuất</button>`}
  <h2>Truy xuất ngược</h2>${(S.d.trace || []).map((b) => `<div class="card"><b>${esc(b.batch)}</b>${b.lots.map((l) => `<div class="meta">${esc(l.lot)} ← ${l.receipts.map((r) => `${esc(r.id)} ${fmt(r.kg)} kg`).join(", ")} ← hộ ${l.households.map(esc).join(", ")} ← thửa ${l.plots.map(esc).join(", ")}</div>`).join("")}</div>`).join("") || '<p class="small">…</p>'}
  <button class="big alt" data-act="back">Quay lại</button>`;
}
function viewShip() {
  const s = (S.d.ships || []).find((x) => x.id === S.sel);
  if (s) return viewShipDetail(s);
  const outs = (S.d.batches || []).flatMap((b) => b.outputs.filter((o) => o.available_kg > 0).map((o) => ({ ...o, batch: b.id })));
  return `<h2>Lô xuất mới</h2>
  <label class="f">Số hợp đồng<input id="x_contract" placeholder="HD-2026-001"></label>
  <label class="f">Nhà nhập khẩu<input id="x_name"></label>
  <label class="f">Địa chỉ nhà nhập khẩu<input id="x_addr"></label>
  <div class="row2"><label class="f">Email<input id="x_email" type="email"></label><label class="f">Quốc gia<select id="x_country">${EU.map(([c, n]) => `<option value="${c}">${c} · ${n}</option>`).join("")}</select></label></div>
  <div class="row2"><label class="f">Mã HS<input id="x_hs" value="0901 11"></label><label class="f">Ngày tàu chạy<input id="x_etd" type="date"></label></div>
  <label class="f">Mô tả hàng<input id="x_desc" value="Cà phê Robusta nhân xanh, chưa rang, chưa khử caffeine"></label>
  <div class="row2"><label class="f">Số container<input id="x_cont"></label><label class="f">Số chì<input id="x_seal"></label></div>
  <h3>Lấy hàng từ mẻ chế biến</h3>${outs.map((o) => `<label class="f">${esc(o.batch)} · ${esc(o.grade)} · còn ${fmt(o.available_kg)} kg<input class="x_item" type="number" min="0" max="${o.available_kg}" data-id="${o.id}" inputmode="decimal" placeholder="0"></label>`).join("") || '<p class="small">Chưa có hàng ra nào còn để xuất.</p>'}
  <button class="big" data-act="mkship" ${outs.length ? "" : "disabled"}>Tạo lô xuất và kiểm 7 nhóm</button>
  <h2>Các lô xuất</h2>${(S.d.ships || []).map((x) => `<button class="card" data-act="shipopen" data-id="${esc(x.id)}"><b>${esc(x.id)} · ${esc(x.importer_name)}</b><div class="meta">${fmt(x.check.kg)} kg · ${esc(x.importer_country)} · HĐ ${esc(x.contract_no)}${x.dds_reference ? ` · DDS ${esc(x.dds_reference)}` : ""}</div>${x.check.ok ? '<span class="chip ok">Đạt 7 nhóm</span>' : '<span class="chip bad">Chưa đạt</span>'}${x.status === "shipped" ? '<span class="chip n">Đã xuất</span>' : ""}</button>`).join("") || '<p class="small">Chưa có lô xuất nào.</p>'}`;
}

function viewData() {
  const g = S.d.reg; if (!g) return "<p>Đang tải…</p>";
  const pending = (S.d.reqs || []).filter((r) => ["open", "responded"].includes(r.status)), closed = (S.d.reqs || []).filter((r) => !["open", "responded"].includes(r.status));
  const reqCard = (r) => `<div class="card req" data-rid="${esc(r.id)}"><b>${esc(r.label)}</b> · ${esc(r.household_name)} <span class="chip ${r.overdue || r.late_reply ? "bad" : STATUS[r.status][1]}">${r.overdue ? "Quá hạn" : r.late_reply ? "Trễ trả lời" : STATUS[r.status][0]}</span><div class="meta">${esc(r.id)} · ${esc(r.household_id)} · gửi ${esc(r.created_at)}${["open", "responded"].includes(r.status) ? ` · trả lời trước ${esc(r.respond_by)} · xong trước ${esc(r.due_by)}` : ""}</div>${r.detail ? `<div class="meta">“${esc(r.detail)}”</div>` : ""}${r.outcome ? `<div class="msg ok">${esc(r.outcome)}</div>` : ""}
    ${["open", "responded"].includes(r.status) ? `<label class="f">Ghi chú<input class="rq_note" data-rid="${esc(r.id)}" placeholder="${r.kind === "correct" ? "Đã sửa gì" : "Ghi chú, lý do từ chối"}"></label><div class="row3">${r.status === "open" ? `<button class="mini" data-act="rqrespond" data-id="${esc(r.id)}">Đã trả lời</button>` : "<span></span>"}<button class="mini" data-act="rqdone" data-id="${esc(r.id)}">${r.kind === "delete" ? "Xóa / hạn chế" : r.kind === "correct" ? "Đã sửa xong" : "Thực hiện"}</button><button class="mini alt" data-act="rqrefuse" data-id="${esc(r.id)}">Từ chối</button></div>` : ""}</div>`;
  return `<h2>Bảo vệ dữ liệu cá nhân</h2>
  <div class="stat"><div><b>${fmt(g.data_subjects)}</b>hộ có dữ liệu (ngưỡng ${fmt(g.subject_threshold)})</div><div><b>${fmt(g.consented)}</b>hộ đang đồng ý</div><div><b class="${g.requests_overdue ? "bad" : ""}">${g.requests_open}</b>yêu cầu đang mở${g.requests_overdue ? ` · ${g.requests_overdue} quá hạn` : ""}</div><div><b>${g.transfers.length}</b>lần gửi ra nước ngoài</div></div>
  ${g.over_threshold ? '<div class="msg bad">Đã từ 100.000 chủ thể: không còn được miễn nghĩa vụ của doanh nghiệp nhỏ.</div>' : ""}
  ${g.ctia_due_by ? `<div class="msg warn">Hồ sơ đánh giá tác động chuyển dữ liệu ra nước ngoài: nộp Bộ Công an trước ${esc(g.ctia_due_by)} (60 ngày từ lần gửi đầu), cập nhật 6 tháng một lần.</div>` : ""}
  <p class="small">Dữ liệu nhạy cảm: ${esc(g.sensitive_data)}. Lưu tại ${esc(g.storage_location)}. Thông báo bản ${esc(g.notice_version)}.</p>
  <h2>Yêu cầu của chủ thể dữ liệu</h2>${pending.map(reqCard).join("") || '<p class="small">Không có yêu cầu nào đang mở.</p>'}
  ${closed.length ? `<details><summary class="small">Đã xử lý (${closed.length})</summary>${closed.map(reqCard).join("")}</details>` : ""}
  <h2>Sổ chuyển dữ liệu ra nước ngoài</h2>${g.transfers.map((t) => `<div class="card"><b>${esc(t.recipient_name)}</b> <span class="meta">${esc(t.recipient_country)}</span><div class="meta">${esc(t.at)} · lô xuất ${esc(t.shipment_id)} · ${t.households} hộ, ${t.plots} thửa · ${esc(t.data_categories)}</div><div class="meta">Cơ sở: ${esc(t.legal_basis)} · SHA-256 ${esc(t.sha256.slice(0, 16))}…</div></div>`).join("") || '<p class="small">Chưa gửi lần nào.</p>'}`;
}

function viewExporter() {
  if (S.tab === "cover") {
    const c = S.d.cover; if (!c) return "<p>Đang tải…</p>";
    return `<h2>Độ phủ hồ sơ</h2><div class="stat"><div><b>${c.consented}/${c.households}</b>hộ đã đồng ý chia sẻ</div><div><b>${c.plots_ready}/${c.plots}</b>thửa không còn lỗi chặn</div><div><b>${fmt(c.kg_eu)} kg</b>đủ điều kiện EU</div><div><b>${fmt(c.kg_received ? (c.kg_eu / c.kg_received) * 100 : 0)}%</b>khối lượng đã nhận</div></div>
    <h2>Việc cần làm</h2>${c.todo.map((x) => `<div class="card"><b>${esc(x.household)}${x.name ? " · " + esc(x.name) : ""}</b>${msgs(x.issues)}</div>`).join("") || '<p class="small">Không còn việc nào.</p>'}`;
  }
  if (S.tab === "proc") return viewProc();
  if (S.tab === "ship") return viewShip();
  if (S.tab === "data") return viewData();
  return viewLots();
}

function render() {
  const app = $("#app");
  if (!S.token || !S.user) { app.innerHTML = viewLogin(); return; }
  const r = role(); if (!S.tab || !TABS[r].some(([k]) => k === S.tab)) S.tab = TABS[r][0][0];
  const body = r === "farmer" ? viewFarmer() : r === "agent" ? viewAgent() : viewExporter();
  const sub = S.acting ? `Đang nhập thay cho ${esc(S.acting.name)}` : S.user.role === "farmer" ? "Nông hộ" : S.user.role === "agent" ? "Đại lý, HTX" : "Doanh nghiệp sản xuất, xuất khẩu";
  app.innerHTML = `<div class="hd"><div class="row"><div><b>${esc(S.user.name)}</b><small>${sub}</small></div><span id="net" class="net"></span></div></div>
  ${S.acting ? `<div class="assist"><span>Mọi thửa sẽ ghi “đại lý nhập thay”</span><button data-act="endassist">Xong</button></div>` : ""}
  <main>${body}</main><nav class="tabs">${TABS[r].map(([k, l]) => `<button data-act="tab" data-v="${k}" aria-current="${k === S.tab ? "page" : "false"}">${l}</button>`).join("")}</nav>`;
  renderNet(); renderToast();
}

/* ---------- actions ---------- */
function dropSession() { ls.clearCache(); ls.del("sv_token"); ls.del("sv_user"); S.token = null; S.user = null; S.acting = null; S.d = {}; render(); }
async function logout() {
  const left = mine().length;
  try { await api("/api/logout", { method: "POST" }); } catch { /* offline: the token expires on its own */ }
  dropSession();
  if (left) toast(`Còn ${left} bản ghi chưa gửi. Sẽ gửi khi bạn đăng nhập lại.`);
}
async function openTicket(code) {
  try { S.d.ticket = await api(`/api/tickets/${encodeURIComponent(code.toUpperCase())}`); render(); } catch (e) { toast(e.message); }
}
async function savePlot() {
  const d = S.draft;
  const body = { client_id: d.client_id, household_id: S.user.role === "agent" ? hid() : undefined, name: d.name || "Thửa mới", declared_ha: +d.decl || (d.geom === "Polygon" ? +areaHa(d.pts).toFixed(2) : 0), geom_type: d.geom, coordinates: d.geom === "Point" ? d.pts[0] : d.pts, gps_accuracy_m: d.acc, source: d.source, land_doc_type: d.docType || null, land_doc_no: d.docNo || null };
  try {
    const r = await api("/api/plots", { method: "POST", body });
    S.draft = null;
    if (r.queued) toast("Đã lưu trên máy. Sẽ gửi và kiểm tra khi có sóng.");
    else { S.sel = r.id; toast(r.blocking ? "Đã lưu, nhưng thửa còn lỗi cần sửa." : "Đã lưu. Thửa đạt kiểm tra."); }
    load();
  } catch (e) { toast(e.message); }
}
async function openShipment(id) {
  S.sel = id; S.d.gj = null;
  try { S.d.trace = await api(`/api/shipments/${encodeURIComponent(id)}/trace`); } catch { S.d.trace = []; }
  render();
}
async function requestAction(kind, id) {
  const note = ($$(".rq_note").find((x) => x.dataset.rid === id) || {}).value || "";
  if (kind === "rqrespond") { if (!note) return toast("Ghi nội dung đã trả lời hộ."); await api(`/api/requests/${id}/respond`, { method: "POST", body: { note } }); toast("Đã ghi nhận trả lời."); }
  else if (kind === "rqrefuse") { if (!note) return toast("Ghi lý do từ chối để báo cho hộ."); await api(`/api/requests/${id}/complete`, { method: "POST", body: { refuse: true, outcome: note } }); toast("Đã từ chối và lưu lý do."); }
  else { const r = await api(`/api/requests/${id}/complete`, { method: "POST", body: { outcome: note || null } }); toast(r.outcome); }
  return load();
}

document.addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  try {
    if (f.id === "login") {
      const r = await api("/api/login", { method: "POST", body: { phone: $("#l_phone").value.trim(), pin: $("#l_pin").value } });
      S.token = r.token; S.user = r.user; ls.set("sv_token", r.token); ls.set("sv_user", r.user); S.tab = null; flush(); load();
    } else if (f.id === "lookup") { await openTicket($("#code").value.trim()); }
    else if (f.id === "newhh") {
      const r = await api("/api/households", { method: "POST", body: { client_id: uuid(), name: $("#n_name").value, phone: $("#n_phone").value || null, commune: $("#n_commune").value, province: $("#n_prov").value } });
      if (r.queued) toast("Đã lưu trên máy, sẽ gửi khi có sóng."); else { S.acting = { id: r.id, name: $("#n_name").value }; S.tab = "me"; }
      load();
    }
  } catch (err) { toast(err.message); }
});

document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-act]"); if (!b) return;
  const a = b.dataset.act, id = b.dataset.id, d = S.draft;
  try {
    if (a === "tab") { S.tab = b.dataset.v; S.sel = null; S.draft = null; S.d.ticket = null; S.d.gj = null; S.d.preLot = null; S.d.pf = null; stopScan(); return load(); }
    if (a === "plot") { S.sel = S.sel === id ? null : id; return render(); }
    if (a === "add") { S.draft = { client_id: uuid(), geom: "Point", pts: [], acc: null, name: "", decl: "", docType: "", docNo: "", source: "gps" }; return render(); }
    if (a === "mode") { Object.assign(d, { geom: b.dataset.v, pts: [], acc: null }); return render(); }
    if (a === "gps") return startPointFix();
    if (a === "stopgps") return stopPointFix();
    if (a === "corner") return addCorner();
    if (a === "undo") { d.pts.pop(); return render(); }
    if (a === "clear") { d.pts = []; d.acc = null; return render(); }
    if (a === "manual") {
      const lat = $("#m_lat").value.trim(), lon = $("#m_lon").value.trim();
      if (!lat || !lon || isNaN(+lat) || isNaN(+lon)) return toast("Nhập đủ vĩ độ và kinh độ bằng số.");
      Object.assign(d, { geom: "Point", pts: [[+lon, +lat]], acc: null, source: "import", rawLat: lat, rawLon: lon }); return render();
    }
    if (a === "cancel") { S.draft = null; if (S.gps) stopPointFix(); return render(); }
    if (a === "save") return savePlot();
    if (a === "harv") {
      const kg = +$("#h_kg").value; if (!kg) return toast("Nhập khối lượng ước tính.");
      const r = await api("/api/harvests", { method: "POST", body: { client_id: uuid(), plot_id: $("#h_plot").value, season: SEASON, date_from: $("#h_from").value, date_to: $("#h_to").value, est_kg: kg } });
      toast(r.queued ? "Đã lưu trên máy, sẽ gửi khi có sóng." : "Đã lưu đợt hái."); return load();
    }
    if (a === "ticket") {
      const plots = $$(".s_pl:checked").map((x) => x.value), kg = +$("#s_kg").value;
      if (!plots.length || !kg) return toast("Chọn ít nhất một thửa và nhập khối lượng.");
      const r = await api("/api/tickets", { method: "POST", body: { client_id: uuid(), household_id: S.user.role === "agent" ? hid() : undefined, plot_ids: plots, season: SEASON, kg } });
      if (r.queued) { toast("Phiếu sẽ có mã khi có sóng."); return load(); }
      S.d.tickets = [r, ...(S.d.tickets || [])]; S.sel = r.code; return render();
    }
    if (a === "ticketopen") { S.sel = id; return render(); }
    if (a === "back") { S.sel = null; S.d.ticket = null; S.d.gj = null; return load(); }
    if (a === "logout") return logout();
    if (a === "consent") {
      const given = b.dataset.v === "1", body = { given, notice_sha256: S.notice?.sha256 || "" };
      if (S.acting) { body.method = $("#c_method").value; body.evidence_ref = $("#c_ref").value.trim(); if (given && !body.evidence_ref) return toast("Nhập số phiếu giấy hộ đã ký."); }
      const r = await api(`/api/households/${hid()}/consent`, { method: "POST", body });
      toast(r.queued ? "Đã lưu trên máy, sẽ gửi khi có sóng." : given ? "Đã ghi nhận đồng ý." : "Đã rút lại đồng ý. Có hiệu lực ngay."); return load();
    }
    if (a === "export") { const r = await api(`/api/households/${hid()}/export`, { raw: true }); saveFile(JSON.stringify(r.data, null, 1), `du-lieu-${hid()}.json`); toast("Đã tải dữ liệu của bạn."); return load(); }
    if (a === "request") {
      const kind = $("#rq_kind").value, detail = $("#rq_detail").value.trim();
      if (kind === "correct" && !detail) return toast("Ghi rõ cần sửa thông tin nào.");
      const r = await api(`/api/households/${hid()}/requests`, { method: "POST", body: { client_id: uuid(), kind, detail: detail || null } });
      toast(r.queued ? "Đã lưu trên máy, sẽ gửi khi có sóng." : `Đã gửi yêu cầu ${r.id}. Công ty trả lời trước ${r.respond_by}.`); return load();
    }
    if (a === "scan") return startScan();
    if (a === "stopscan") return stopScan();
    if (a === "openticket") return openTicket(id);
    if (a === "receive") {
      const tk = S.d.ticket, kg = +$("#r_kg").value; if (!kg) return toast("Nhập khối lượng cân thực nhận.");
      const m = $("#r_m").value;
      const r = await api("/api/receipts", { method: "POST", body: { client_id: uuid(), ticket_code: tk.code, kg, moisture: m === "" ? null : +m } });
      toast(r.queued ? "Đã lưu trên máy, sẽ gửi khi có sóng." : `Đã tạo ${r.id} ở ${r.eu_eligible ? "dòng EU" : "dòng thường"}.`); S.d.ticket = null; return load();
    }
    if (a === "assist") { const h = (S.d.households || []).find((x) => x.id === id); S.acting = { id, name: h ? h.name : id }; S.tab = "plots"; return load(); }
    if (a === "endassist") { S.acting = null; S.draft = null; S.tab = "assist"; return load(); }
    if (a === "mklot") {
      const ids = $$(".lotpick:checked").map((x) => x.value); if (!ids.length) return toast("Chọn ít nhất một phiếu.");
      const r = await api("/api/lots", { method: "POST", body: { name: $("#lot_name").value || "Lô mới", receipt_ids: ids } });
      await load(); S.sel = r.lot_id; return render();
    }
    if (a === "lotopen") { S.sel = id; return render(); }
    if (a === "toproc") { S.d.preLot = S.sel; S.d.pf = null; S.tab = "proc"; S.sel = null; return load(); }
    if (a === "addout") { pf().rows.push({ grade: "", kg: "" }); return render(); }
    if (a === "mkbatch") {
      const f = pf(), outputs = f.rows.filter((o) => o.grade && +o.kg > 0).map((o) => ({ grade: o.grade, kg: +o.kg }));
      if (!f.lots.length) return toast("Chọn ít nhất một lô nguyên liệu.");
      if (!+f.input || !outputs.length) return toast("Nhập cân vào và ít nhất một loại hàng ra.");
      const r = await api("/api/batches", { method: "POST", body: { name: f.name || "Mẻ mới", lot_ids: f.lots, input_kg: +f.input, byproduct_kg: +f.by || 0, outputs } });
      S.d.pf = null; S.d.preLot = null; toast(r.warnings.length ? `Đã tạo ${r.id}. Lưu ý: ${r.warnings.join(" ")}` : `Đã tạo ${r.id}, thu hồi ${fmt(r.recovery * 100, 1)}%.`); return load();
    }
    if (a === "mkship") {
      const items = $$(".x_item").filter((x) => +x.value > 0).map((x) => ({ output_id: +x.dataset.id, kg: +x.value }));
      if (!items.length) return toast("Nhập khối lượng lấy từ ít nhất một mẻ.");
      const body = { contract_no: $("#x_contract").value.trim(), importer_name: $("#x_name").value.trim(), importer_address: $("#x_addr").value.trim(), importer_email: $("#x_email").value.trim(), importer_country: $("#x_country").value, hs_code: $("#x_hs").value.trim() || "0901 11", description: $("#x_desc").value.trim(), container_no: $("#x_cont").value.trim() || null, seal_no: $("#x_seal").value.trim() || null, etd: $("#x_etd").value || null, items };
      const r = await api("/api/shipments", { method: "POST", body });
      await load(); return openShipment(r.id);
    }
    if (a === "shipopen") return openShipment(id);
    if (a === "gj") {
      const r = await api(`/api/shipments/${encodeURIComponent(S.sel)}/geojson`, { method: "POST", raw: true });
      S.d.gj = JSON.stringify(r.data, null, 1).replace(/\[\s+(-?[\d.]+),\s+(-?[\d.]+)\s+\]/g, "[$1, $2]"); S.d.gjSha = r.headers.get("x-sha256") || "";
      S.d.ships = await api("/api/shipments"); toast("Đã ghi vào sổ chuyển dữ liệu ra nước ngoài."); return render();
    }
    if (a === "savegj") return saveFile(S.d.gj, `${S.sel}.geojson`, "application/geo+json");
    if (a === "copy") { await navigator.clipboard.writeText(S.d.gj); return toast("Đã chép GeoJSON."); }
    if (a === "dossier") { const r = await api(`/api/shipments/${encodeURIComponent(S.sel)}/dossier`, { raw: true }); saveFile(JSON.stringify(r.data, null, 1), `${S.sel}-ho-so.json`); return toast(r.data.ready ? "Đã tải hồ sơ." : "Đã tải hồ sơ, nhưng lô chưa đạt đủ 7 nhóm."); }
    if (a === "dds") { await api(`/api/shipments/${encodeURIComponent(S.sel)}/dds`, { method: "POST", body: { reference: $("#dds_ref").value, verification: $("#dds_ver").value || null } }); S.d.ships = await api("/api/shipments"); toast("Đã lưu mã DDS."); return render(); }
    if (a === "shipit") { const r = await api(`/api/shipments/${encodeURIComponent(S.sel)}/ship`, { method: "POST" }); S.d.ships = await api("/api/shipments"); toast(`Đã xuất. Giữ hồ sơ đến ${r.retain_until}.`); return render(); }
    if (["rqrespond", "rqdone", "rqrefuse"].includes(a)) return requestAction(a, id);
  } catch (err) { toast(err.message); }
});

function refreshProc() { const el = $("#psum"); if (el) el.innerHTML = procSummary(); }

document.addEventListener("change", (e) => {
  const t = e.target;
  if (S.draft && t.id === "d_doct") { S.draft.docType = t.value; refreshChecks(); }
  if (t.classList.contains("bl_lot")) {
    const f = pf(); f.lots = $$(".bl_lot:checked").map((x) => x.value);
    const kg = (S.d.lots || []).filter((l) => f.lots.includes(l.lot_id)).reduce((x, l) => x + l.kg, 0);
    f.input = kg ? String(kg) : ""; if ($("#b_in")) $("#b_in").value = f.input; refreshProc();
  }
});
document.addEventListener("input", (e) => {
  const t = e.target, d = S.draft;
  if (S.tab === "proc" && S.d.pf) {
    const f = S.d.pf;
    if (t.id === "b_name") f.name = t.value;
    else if (t.id === "b_in") f.input = t.value;
    else if (t.id === "b_by") f.by = t.value;
    else if (t.classList.contains("o_grade")) f.rows[+t.dataset.i].grade = t.value.trim();
    else if (t.classList.contains("o_kg")) f.rows[+t.dataset.i].kg = t.value;
    refreshProc(); return;
  }
  if (!d) return;
  if (t.id === "d_name") d.name = t.value;
  else if (t.id === "d_decl") { d.decl = t.value; refreshChecks(); }
  else if (t.id === "d_docn") { d.docNo = t.value; refreshChecks(); }
});
function refreshChecks() { const el = $("#chk"); if (el) el.innerHTML = msgs(quickChecks(S.draft)); }

if ("serviceWorker" in navigator && location.protocol !== "file:") navigator.serviceWorker.register("sw.js").catch(() => {});
render();
if (S.token) { flush(); load(); } else load();
