// 駐禁マップ 本体
// areas.json（エリアの一覧）と parking_<エリア>.json（前処理パイプラインの出力）を読み込んで、
// 道路を色分けして表示する。

// ---- 設定の初期値（PLAN.md「判定パラメータ」）----
const DEFAULTS = { sub: 1.0, green: 5.2, yellow: 4.7 };
const STORE_KEY = "parkingMapSettings";
const AREA_KEY = "parkingMapArea"; // 最後に見たエリアを覚えておく
const CENTER = [35.125, 136.99]; // エリアの一覧を読むまでの仮の中心

// 色（style.css の :root と同じ値）
const css = getComputedStyle(document.documentElement);
const COLOR = {};
for (const k of ["green", "yellow", "pink", "red", "orange", "grey"]) {
  COLOR[k] = css.getPropertyValue("--" + k).trim();
}

// ---- 設定の読み書き（localStorage に保存）----
function loadSettings() {
  try {
    return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(STORE_KEY) || "{}") };
  } catch (e) {
    return { ...DEFAULTS };
  }
}
let settings = loadSettings();
function saveSettings() {
  localStorage.setItem(STORE_KEY, JSON.stringify(settings));
}

// ---- 時刻 ----
// 「今」モードのときは null。日時を指定したときは Date が入る
let chosenTime = null;
const currentTime = () => chosenTime || new Date();

// "700" → 700、"1700" → 1700 のように HHMM の数値にする
const hhmm = (s) => parseInt(s, 10);
// 700 → "7:00"
const fmt = (n) => Math.floor(n / 100) + ":" + String(n % 100).padStart(2, "0");

// 時間指定の駐禁が、日時 t に有効かどうか
// ※ 曜日の条件（days）は、コードの意味が未確認のため反映していない
function isTimeActive(p, t) {
  const from = hhmm(p.time_from), to = hhmm(p.time_to);
  if (isNaN(from) || isNaN(to)) return true; // 読めないときは安全側（駐禁扱い）
  const now = t.getHours() * 100 + t.getMinutes();
  return from <= to ? from <= now && now < to   // 例：7:00〜17:00
                    : now >= from || now < to;   // 例：22:00〜6:00（日をまたぐ）
}

// ---- 判定と色 ----
// 戻り値：{ key: 色の名前, label: 表示する言葉 }
function judge(p, t) {
  if (p.cat === "allday") return { key: "red", label: "駐車禁止（終日）" };
  if (p.cat === "crossing") return { key: "grey", label: "交差点・横断歩道の付近（法定の駐停車禁止の可能性）" };
  if (p.cat === "time" && isTimeActive(p, t)) return { key: "orange", label: "駐車禁止（この時間は規制中）" };
  const w = p.width_m - settings.sub; // 補正後の道幅
  if (w >= settings.green) return { key: "green", label: "候補（駐禁データなし・道幅に余裕あり）" };
  if (w >= settings.yellow) return { key: "yellow", label: "ギリギリ（寄せ方しだい）" };
  return { key: "pink", label: "狭い（余地が足りない可能性）" };
}

function styleOf(feature) {
  const j = judge(feature.properties, currentTime());
  return { color: COLOR[j.key], weight: j.key === "grey" ? 3 : 4, opacity: 0.9 };
}

// 道路をタップしたときの吹き出し
function popupOf(feature) {
  const p = feature.properties;
  const t = currentTime();
  const j = judge(p, t);
  let html = `<b style="color:${COLOR[j.key]}">■</b> <b>${j.label}</b><br>` +
    (p.width_m > 0
      ? `推定道幅：${p.width_m.toFixed(1)} m（補正後 ${(p.width_m - settings.sub).toFixed(1)} m）`
      : "推定道幅：測れない（広い道や、片側に道路縁がない道）");
  if (p.cat === "time") {
    html += `<br>時間指定の駐禁：${fmt(hhmm(p.time_from))}〜${fmt(hhmm(p.time_to))}` +
      `<br><small>曜日コード ${p.days || "なし"}（曜日の条件はまだ反映していません）</small>`;
  }
  return html;
}

// ---- 地図 ----
const map = L.map("map", {
  center: CENTER, zoom: 15, zoomControl: false,
  preferCanvas: true, // 線が多いので Canvas で描く（速い）
});
L.control.zoom({ position: "topright" }).addTo(map);
L.tileLayer("https://cyberjapandata.gsi.go.jp/xyz/pale/{z}/{x}/{y}.png", {
  maxZoom: 18,
  attribution: '<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank">地理院タイル</a>',
}).addTo(map);

// tolerance：線の周り何pxまでタップを受け付けるか（指で押しやすくする）
const renderer = L.canvas({ tolerance: 10 });
let roads = null;

// parking_<エリア>.json（詰めた形式）を GeoJSON に戻す。形式の説明は pipeline/export.py
function decode(data) {
  const s = data.scale;
  const features = data.f.map((rec) => {
    const [kind, w10, x0, y0] = rec;
    let x = data.origin[0] + x0, y = data.origin[1] + y0;
    const coords = [[x / s, y / s]];
    for (let i = 4; i < rec.length; i += 2) {
      x += rec[i];
      y += rec[i + 1];
      coords.push([x / s, y / s]);
    }
    return {
      type: "Feature",
      properties: { ...data.kinds[kind], width_m: w10 / 10 },
      geometry: { type: "LineString", coordinates: coords },
    };
  });
  return { type: "FeatureCollection", features };
}

// ---- エリア ----
let areas = [];          // areas.json の中身：[{key, name, file, bbox: [西, 南, 東, 北]}]
let currentArea = null;  // 表示中のエリア
let loadToken = 0;       // 読み込みが重なったとき、最後に頼んだものだけ使うための番号

const areaBounds = (a) => L.latLngBounds([a.bbox[1], a.bbox[0]], [a.bbox[3], a.bbox[2]]);
// 地点が入っているエリア（なければ null）
const areaAt = (ll) => areas.find((a) => areaBounds(a).contains(ll)) || null;

// エリアのデータを読み込んで表示する。fit が true なら地図をエリア全体に合わせる
function loadArea(area, fit) {
  currentArea = area;
  localStorage.setItem(AREA_KEY, area.key);
  document.getElementById("area").value = area.key;
  if (fit) map.fitBounds(areaBounds(area));
  const token = ++loadToken;
  fetch(area.file)
    .then((r) => {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    })
    .then((data) => {
      if (token !== loadToken) return; // もっと新しい読み込みが始まっていたら捨てる
      if (roads) map.removeLayer(roads);
      roads = L.geoJSON(decode(data), { style: styleOf, renderer }).addTo(map);
      roads.bindPopup((layer) => popupOf(layer.feature));
    })
    .catch(() => showMessage(`道路データ（${area.file}）を読み込めませんでした。`));
}

fetch("areas.json")
  .then((r) => {
    if (!r.ok) throw new Error(r.status);
    return r.json();
  })
  .then((list) => {
    areas = list;
    const sel = document.getElementById("area");
    for (const a of areas) sel.add(new Option(a.name, a.key));
    // 現在地が分かっていればそのエリア、なければ前回のエリア、それもなければ最初のエリア
    const saved = areas.find((a) => a.key === localStorage.getItem(AREA_KEY));
    const here = me ? areaAt(me.getLatLng()) : null;
    loadArea(here || saved || areas[0], !me);
  })
  .catch(() => {
    showMessage("エリアの一覧（areas.json）を読み込めませんでした。" +
      "前処理パイプライン（pipeline/run_all.py）を実行して web/ に置いてください。");
  });

function showMessage(text) {
  const m = document.getElementById("message");
  m.textContent = text;
  m.hidden = false;
}

// 設定や時刻が変わったら塗り直す
function repaint() {
  if (roads) roads.setStyle(styleOf);
}

// ---- 現在地 ----
let me = null, meCircle = null, firstFix = true;
function onLocation(pos) {
  const ll = [pos.coords.latitude, pos.coords.longitude];
  if (!me) {
    meCircle = L.circle(ll, { radius: pos.coords.accuracy, color: "#2a7fff", weight: 1, fillOpacity: 0.1, interactive: false }).addTo(map);
    me = L.circleMarker(ll, { radius: 8, color: "#fff", weight: 3, fillColor: "#2a7fff", fillOpacity: 1, interactive: false }).addTo(map);
  } else {
    me.setLatLng(ll);
    meCircle.setLatLng(ll).setRadius(pos.coords.accuracy);
  }
  if (firstFix) {
    firstFix = false;
    // 今いる場所が別のエリアなら、そのエリアに切り替える
    const here = areaAt(L.latLng(ll));
    if (here && here !== currentArea) loadArea(here, false);
    map.setView(ll, 17);
  }
}
if ("geolocation" in navigator) {
  navigator.geolocation.watchPosition(onLocation, () => {}, { enableHighAccuracy: true, maximumAge: 10000 });
}
document.getElementById("locate").addEventListener("click", () => {
  if (me) map.setView(me.getLatLng(), Math.max(map.getZoom(), 17));
  else showMessage("現在地を取得できません。位置情報の利用を許可してください。");
});

// ---- 日時の切り替え ----
const whenInput = document.getElementById("when");
// Date → datetime-local の入力欄の形式（"2026-12-06T14:30"）
function toLocalInput(d) {
  const z = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${z(d.getMonth() + 1)}-${z(d.getDate())}T${z(d.getHours())}:${z(d.getMinutes())}`;
}
function setNow() {
  chosenTime = null;
  whenInput.value = toLocalInput(new Date());
  repaint();
}
whenInput.addEventListener("change", () => {
  chosenTime = whenInput.value ? new Date(whenInput.value) : null;
  repaint();
});
document.getElementById("now").addEventListener("click", setNow);
// 「今」モードのときは1分ごとに時計を進めて塗り直す
setInterval(() => { if (!chosenTime) setNow(); }, 60 * 1000);
setNow();

// ---- 設定パネル ----
const panel = document.getElementById("settings");
const sliders = ["sub", "green", "yellow"];

function showSettings() {
  for (const k of sliders) {
    document.getElementById(k).value = settings[k];
    document.getElementById(k + "Out").textContent = settings[k].toFixed(1) + " m";
  }
}
for (const k of sliders) {
  document.getElementById(k).addEventListener("input", (e) => {
    settings[k] = parseFloat(e.target.value);
    // 「ギリギリ」は「候補」より大きくできないようにそろえる
    if (k === "green" && settings.yellow > settings.green) settings.yellow = settings.green;
    if (k === "yellow" && settings.green < settings.yellow) settings.green = settings.yellow;
    showSettings();
    saveSettings();
    repaint();
  });
}
document.getElementById("openSettings").addEventListener("click", () => { showSettings(); panel.hidden = false; });
document.getElementById("closeSettings").addEventListener("click", () => { panel.hidden = true; });
document.getElementById("area").addEventListener("change", (e) => {
  const a = areas.find((x) => x.key === e.target.value);
  if (a) {
    loadArea(a, true);
    panel.hidden = true;
  }
});
document.getElementById("reset").addEventListener("click", () => {
  settings = { ...DEFAULTS };
  saveSettings();
  showSettings();
  repaint();
});
