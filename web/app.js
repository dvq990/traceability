"use strict";
/* Sổ Vườn web app: one file, no build step. Works offline: reads come from the last copy saved on the phone,
   writes go to an outbox and are sent when signal returns. Every write carries a client_id made on the phone,
   so sending it twice never creates two records on the server. */

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const fmt = (x, d = 0) => Number(x || 0).toLocaleString("vi-VN", { maximumFractionDigits: d });
const uuid = () => (crypto.randomUUID ? crypto.randomUUID() : "id-" + Date.now() + "-" + Math.random().toString(16).slice(2));
const ACC_GOOD = 10, ACC_MAX = 15, POLY_HA = 4;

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
};

/* ---------- state ---------- */
const S = { token: ls.get("sv_token", null), user: ls.get("sv_user", null), tab: null, acting: null, draft: null, sel: null, gps: null, scan: null, toast: "", d: {} };

/* ---------- API with offline cache and outbox ---------- */
const QUEUEABLE = [/^\/api\/plots$/, /^\/api\/harvests$/, /^\/api\/tickets$/, /^\/api\/receipts$/, /^\/api\/households$/, /^\/api\/households\/[^/]+\/consent$/];
const outbox = () => ls.get("sv_outbox", []);
async function api(path, { method = "GET", body } = {}) {
  const opts = { method, headers: { "Content-Type": "application/json" } };
  if (S.token) opts.headers.Authorization = "Bearer " + S.token;
  if (body) opts.body = JSON.stringify(body);
  let res;
  try { res = await fetch(path, opts); } catch {
    if (method === "GET") { const c = ls.get("sv_cache:" + path); if (c !== undefined) return c; throw new Error("Mất sóng và chưa có dữ liệu lưu sẵn trên máy."); }
    if (QUEUEABLE.some((r) => r.test(path))) { ls.set("sv_outbox", [...outbox(), { path, body }]); renderNet(); return { queued: true }; }
    throw new Error("Mất sóng. Thử lại khi có sóng.");
  }
  const isJson = (res.headers.get("content-type") || "").includes("json");
  const data = isJson ? await res.json() : await res.text();
  if (!res.ok) {
    if (res.status === 401 && path !== "/api/login") logout();
    const err = new Error(typeof data.detail === "string" ? data.detail : "Máy chủ báo lỗi " + res.status);
    err.status = res.status; err.data = data; throw err;
  }
  if (method === "GET") ls.set("sv_cache:" + path, data);
  return data;
}
let flushing = false;
async function flush() {
  if (flushing || !S.token) return;
  flushing = true;
  try {
    let box = outbox();
    while (box.length) {
      const item = box[0];
      try { await api(item.path, { method: "POST", body: item.body }); }
      catch (e) {
        if (!e.status) break; // still offline
        ls.set("sv_outbox_errors", [...ls.get("sv_outbox_errors", []), { path: item.path, error: e.message, at: new Date().toISOString() }]);
      }
      box = outbox().slice(1); ls.set("sv_outbox", box);
    }
  } finally { flushing = false; renderNet(); }
}
window.addEventListener("online", () => { flush().then(load); });
window.addEventListener("offline", renderNet);
setInterval(flush, 20000);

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

/* ---------- GPS ---------- */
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
function renderNet() { const el = $("#net"); if (!el) return; const n = outbox().length, on = navigator.onLine; el.className = "net" + (on ? "" : " off"); el.textContent = (on ? "Có sóng" : "Mất sóng") + (n ? ` · chờ gửi ${n}` : ""); }

/* ---------- data loading ---------- */
const role = () => (S.acting ? "farmer" : S.user?.role);
const hid = () => (S.user?.role === "farmer" ? S.user.household_id : S.acting?.id);
const q = (path) => (S.user?.role === "farmer" ? path : `${path}?household_id=${encodeURIComponent(hid())}`);
async function load() {
  if (!S.token) return render();
  const r = role();
  if (!S.tab || !TABS[r].some(([k]) => k === S.tab)) S.tab = TABS[r][0][0];
  try {
    const t = S.tab;
    if (r === "farmer") {
      S.d.plots = await api(q("/api/plots"));
      if (t === "harv") S.d.harv = await api(q("/api/harvests"));
      if (t === "sell") S.d.tickets = await api(q("/api/tickets"));
      if (t === "me") { S.d.hh = S.user.role === "farmer" ? (await api("/api/me")).household : (await api("/api/households")).find((h) => h.id === hid()); S.d.log = await api(`/api/households/${hid()}/access-log`).catch(() => []); }
    } else if (r === "agent") {
      if (t === "intake") S.d.open = await api("/api/tickets?status=open");
      if (t === "assist") S.d.households = await api("/api/households");
      if (t === "recs") S.d.recs = await api("/api/receipts");
    } else if (r === "exporter") {
      if (t === "lot") { S.d.recs = await api("/api/receipts"); S.d.lots = await api("/api/lots"); }
      if (t === "cover") S.d.cover = await api("/api/coverage");
    }
  } catch (e) { toast(e.message); }
  render();
}

/* ---------- views ---------- */
const TABS = { farmer: [["plots", "Vườn"], ["harv", "Thu hoạch"], ["sell", "Bán"], ["me", "Hồ sơ"]], agent: [["intake", "Nhận hàng"], ["assist", "Nhập thay hộ"], ["recs", "Đã nhận"]], exporter: [["lot", "Lô EU"], ["cover", "Độ phủ"]] };

function viewLogin() {
  return `<div class="hd"><b>Sổ Vườn</b><small>Hồ sơ EUDR cho vườn cà phê</small></div><main>
  <form id="login"><label class="f">Số điện thoại<input id="l_phone" inputmode="tel" autocomplete="username" required></label>
  <label class="f">Mã PIN<input id="l_pin" type="password" inputmode="numeric" autocomplete="current-password" required></label>
  <button class="big">Đăng nhập</button></form>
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
  <details><summary class="small">Không có GPS? Nhập tọa độ tay</summary><div class="row2"><label class="f">Vĩ độ<input id="m_lat" inputmode="decimal" placeholder="12.705842"></label><label class="f">Kinh độ<input id="m_lon" inputmode="decimal" placeholder="108.044613"></label></div><button class="big alt" data-act="manual">Dùng tọa độ này</button></details>
  <label class="f">Tên thửa<input id="d_name" value="${esc(d.name)}" placeholder="Ví dụ: Rẫy suối"></label>
  <label class="f">Diện tích theo giấy tờ (ha)<input id="d_decl" type="number" step="0.1" min="0" inputmode="decimal" value="${esc(d.decl)}"></label>
  <label class="f">Giấy tờ đất<select id="d_doct"><option value="">Chưa có</option>${["Giấy chứng nhận QSDĐ", "Hợp đồng thuê đất", "Giấy tờ khác"].map((o) => `<option ${o === d.docType ? "selected" : ""}>${o}</option>`).join("")}</select></label>
  <label class="f">Số giấy tờ<input id="d_docn" value="${esc(d.docNo)}"></label>
  <div id="chk">${msgs(iss)}</div>
  <div class="row2"><button class="big alt" data-act="cancel">Hủy</button><button class="big" data-act="save" ${d.pts.length ? "" : "disabled"}>Lưu thửa</button></div>`;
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
  const h = S.d.hh || {};
  return `<h2>Hồ sơ</h2><div class="card"><b>${esc(h.name)}</b><div class="meta">${esc(h.commune)}, ${esc(h.province)} · mã hộ ${esc(h.id)}</div></div>
  <label class="ck"><input type="checkbox" id="consent" ${h.consent ? "checked" : ""}><span>Tôi đồng ý chia sẻ <b>tọa độ thửa, diện tích, niên vụ và khối lượng bán</b> với đại lý và doanh nghiệp mua cà phê của tôi, để làm hồ sơ xuất khẩu sang châu Âu. Tên, số điện thoại và giấy tờ đất của tôi không gửi ra nước ngoài. Tôi rút lại được bất cứ lúc nào.</span></label>
  ${S.acting ? '<p class="small">Đại lý ghi nhận thay: chỉ đánh dấu khi hộ đã đồng ý trực tiếp và ký phiếu giấy.</p>' : ""}
  <h2>Ai đã xem dữ liệu của tôi</h2>${(S.d.log || []).map((a) => `<div class="card"><div class="meta">${esc(a.at)} · ${esc(a.display_name)} · ${esc(a.action)}</div></div>`).join("") || '<p class="small">Chưa có ai xem.</p>'}
  ${S.acting ? "" : '<button class="big alt" data-act="logout">Đăng xuất</button>'}`;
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
    return `<h2>Nhập thay cho hộ</h2>${(S.d.households || []).map((h) => `<button class="card" data-act="assist" data-id="${esc(h.id)}"><b>${esc(h.name)}</b><div class="meta">${esc(h.commune)} · ${h.plots} thửa · ${h.consent ? "đã đồng ý chia sẻ" : "chưa đồng ý chia sẻ"}</div></button>`).join("")}
    <h2>Thêm hộ mới</h2><form id="newhh"><label class="f">Họ tên chủ hộ<input id="n_name" required></label><label class="f">Số điện thoại<input id="n_phone" inputmode="tel"></label><label class="f">Xã<input id="n_commune" required></label><label class="f">Tỉnh<input id="n_prov" value="Đắk Lắk" required></label><button class="big">Thêm hộ</button></form>`;
  }
  return `<h2>Phiếu đã nhận</h2>` + ((S.d.recs || []).map((r) => `<div class="card"><b>${esc(r.id)}</b> <span class="meta">${esc(r.ticket_code)}</span><div class="meta">${esc(r.household_name)} · ${fmt(r.kg)} kg${r.moisture != null ? ` · ẩm ${fmt(r.moisture, 1)}%` : ""} · ${esc(r.received_at)}</div>${r.eu_eligible ? '<span class="chip ok">Dòng EU</span>' : '<span class="chip n">Dòng thường</span>'}</div>`).join("") || '<p class="small">Chưa nhận phiếu nào.</p>');
}

function viewExporter() {
  if (S.tab === "cover") {
    const c = S.d.cover; if (!c) return "<p>Đang tải…</p>";
    return `<h2>Độ phủ hồ sơ</h2><div class="stat"><div><b>${c.consented}/${c.households}</b>hộ đã đồng ý chia sẻ</div><div><b>${c.plots_ready}/${c.plots}</b>thửa không còn lỗi chặn</div><div><b>${fmt(c.kg_eu)} kg</b>đủ điều kiện EU</div><div><b>${fmt(c.kg_received ? (c.kg_eu / c.kg_received) * 100 : 0)}%</b>khối lượng đã nhận</div></div>
    <h2>Việc cần làm</h2>${c.todo.map((x) => `<div class="card"><b>${esc(x.household)}${x.name ? " · " + esc(x.name) : ""}</b>${msgs(x.issues)}</div>`).join("") || '<p class="small">Không còn việc nào.</p>'}`;
  }
  const lot = (S.d.lots || []).find((l) => l.lot_id === S.sel);
  if (lot) {
    return `<h2>${esc(lot.lot_id)} · ${esc(lot.name)}</h2><div class="g7">${lot.groups.map((g) => `<div class="${g.ok ? "" : "bad"}"><b>${esc(g.group)}</b><span>${esc(g.ok ? g.summary : g.problems.join("; "))}</span></div>`).join("")}</div>
    <button class="big" data-act="gj" ${lot.ok ? "" : "disabled"}>Xuất gói tọa độ GeoJSON</button>${S.d.gj ? `<pre class="gj" id="gjtext">${esc(S.d.gj)}</pre><div class="row2"><button class="big alt" data-act="copy">Chép</button><a class="big alt" style="text-align:center;line-height:52px;text-decoration:none" href="${S.d.gjUrl}" download="${esc(lot.lot_id)}.geojson">Tải file</a></div>` : ""}
    <button class="big alt" data-act="back">Quay lại</button>`;
  }
  const free = (S.d.recs || []).filter((r) => r.eu_eligible && !r.lot_id);
  return `<h2>Tạo lô xuất EU</h2>${free.map((r) => `<label class="ck"><input type="checkbox" class="lotpick" value="${esc(r.id)}"><span><b>${esc(r.id)}</b> · ${esc(r.household_name)} · ${fmt(r.kg)} kg</span></label>`).join("") || '<p class="small">Chưa có phiếu dòng EU nào chưa vào lô.</p>'}
  <label class="f">Tên lô<input id="lot_name" value="Container ${today()}"></label><button class="big" data-act="mklot" ${free.length ? "" : "disabled"}>Tạo lô và kiểm 7 nhóm</button>
  <h2>Các lô</h2>${(S.d.lots || []).map((l) => `<button class="card" data-act="lotopen" data-id="${esc(l.lot_id)}"><b>${esc(l.lot_id)} · ${esc(l.name)}</b><div class="meta">${fmt(l.kg)} kg</div>${l.ok ? '<span class="chip ok">Đạt 7 nhóm</span>' : '<span class="chip bad">Chưa đạt</span>'}</button>`).join("") || '<p class="small">Chưa có lô nào.</p>'}`;
}

function render() {
  const app = $("#app");
  if (!S.token || !S.user) { app.innerHTML = viewLogin(); return; }
  const r = role(); if (!S.tab || !TABS[r].some(([k]) => k === S.tab)) S.tab = TABS[r][0][0];
  const body = r === "farmer" ? viewFarmer() : r === "agent" ? viewAgent() : viewExporter();
  const sub = S.acting ? `Đang nhập thay cho ${esc(S.acting.name)}` : S.user.role === "farmer" ? "Nông hộ" : S.user.role === "agent" ? "Đại lý, HTX" : "Doanh nghiệp";
  app.innerHTML = `<div class="hd"><div class="row"><div><b>${esc(S.user.name)}</b><small>${sub}</small></div><span id="net" class="net"></span></div></div>
  ${S.acting ? `<div class="assist"><span>Mọi thửa sẽ ghi “đại lý nhập thay”</span><button data-act="endassist">Xong</button></div>` : ""}
  <main>${body}</main><nav class="tabs">${TABS[r].map(([k, l]) => `<button data-act="tab" data-v="${k}" aria-current="${k === S.tab ? "page" : "false"}">${l}</button>`).join("")}</nav>`;
  renderNet(); renderToast();
}

/* ---------- actions ---------- */
function logout() { ls.del("sv_token"); ls.del("sv_user"); S.token = null; S.user = null; S.acting = null; S.d = {}; render(); }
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
      if (r.queued) toast("Đã lưu trên máy, sẽ gửi khi có sóng."); else { S.acting = { id: r.id, name: $("#n_name").value }; S.tab = "plots"; }
      load();
    }
  } catch (err) { toast(err.message); }
});

document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-act]"); if (!b) return;
  const a = b.dataset.act, id = b.dataset.id, d = S.draft;
  try {
    if (a === "tab") { S.tab = b.dataset.v; S.sel = null; S.draft = null; S.d.ticket = null; S.d.gj = null; stopScan(); return load(); }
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
      const plots = [...document.querySelectorAll(".s_pl:checked")].map((x) => x.value), kg = +$("#s_kg").value;
      if (!plots.length || !kg) return toast("Chọn ít nhất một thửa và nhập khối lượng.");
      const r = await api("/api/tickets", { method: "POST", body: { client_id: uuid(), household_id: S.user.role === "agent" ? hid() : undefined, plot_ids: plots, season: SEASON, kg } });
      if (r.queued) { toast("Phiếu sẽ có mã khi có sóng."); return load(); }
      S.d.tickets = [r, ...(S.d.tickets || [])]; S.sel = r.code; return render();
    }
    if (a === "ticketopen") { S.sel = id; return render(); }
    if (a === "back") { S.sel = null; S.d.ticket = null; S.d.gj = null; return load(); }
    if (a === "logout") return logout();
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
      const ids = [...document.querySelectorAll(".lotpick:checked")].map((x) => x.value); if (!ids.length) return toast("Chọn ít nhất một phiếu.");
      const r = await api("/api/lots", { method: "POST", body: { name: $("#lot_name").value || "Lô mới", receipt_ids: ids } });
      await load(); S.sel = r.lot_id; return render();
    }
    if (a === "lotopen") { S.sel = id; S.d.gj = null; return render(); }
    if (a === "gj") {
      const fc = await api(`/api/lots/${encodeURIComponent(S.sel)}/geojson`);
      const text = JSON.stringify(fc, null, 1).replace(/\[\s+(-?[\d.]+),\s+(-?[\d.]+)\s+\]/g, "[$1, $2]");
      if (S.d.gjUrl) URL.revokeObjectURL(S.d.gjUrl);
      S.d.gj = text; S.d.gjUrl = URL.createObjectURL(new Blob([text], { type: "application/geo+json" })); return render();
    }
    if (a === "copy") { await navigator.clipboard.writeText(S.d.gj); return toast("Đã chép GeoJSON."); }
  } catch (err) { toast(err.message); }
});

document.addEventListener("change", async (e) => {
  const t = e.target;
  if (t.id === "consent") {
    try { const r = await api(`/api/households/${hid()}/consent`, { method: "POST", body: { given: t.checked } }); toast(r.queued ? "Đã lưu trên máy, sẽ gửi khi có sóng." : t.checked ? "Đã ghi nhận đồng ý." : "Đã rút lại đồng ý."); load(); }
    catch (err) { toast(err.message); }
  } else if (S.draft && t.id === "d_doct") { S.draft.docType = t.value; refreshChecks(); }
});
document.addEventListener("input", (e) => {
  const t = e.target, d = S.draft; if (!d) return;
  if (t.id === "d_name") d.name = t.value;
  else if (t.id === "d_decl") { d.decl = t.value; refreshChecks(); }
  else if (t.id === "d_docn") { d.docNo = t.value; refreshChecks(); }
});
function refreshChecks() { const el = $("#chk"); if (el) el.innerHTML = msgs(quickChecks(S.draft)); }

if ("serviceWorker" in navigator && location.protocol !== "file:") navigator.serviceWorker.register("sw.js").catch(() => {});
render();
if (S.token) { flush(); load(); }
