import { invoke } from "@tauri-apps/api/core";
import "./style.css";

const defaults = {
  display: 0,
  left: 0,
  top: 0,
  width: 1280,
  height: 720,
  speakerMode: "all",
  splitPercent: 50,
  excludedTalker: "",
  removeMarkdownItalics: true,
  removeItalicLines: true,
  keepQuotedOnly: false,
  removeBrackets: true,
  intervalMs: 1500,
  voice: "af_nicole",
  language: "a",
  audioDevice: "",
  tesseractPath: "tesseract",
  textSource: "native",
};

let settings = { ...defaults, ...JSON.parse(localStorage.getItem("nicole-settings") || "{}") };
const defaultProfiles = [
  { name: "House Laura", voice: "af_nicole", language: "a" },
  { name: "Codey", voice: "af_bella", language: "a" },
  { name: "Chibi", voice: "af_heart", language: "a" },
  { name: "Office Laura", voice: "bf_emma", language: "b" },
];
let profiles = JSON.parse(localStorage.getItem("nicole-profiles") || "null") || defaultProfiles;
let activeProfile = Number(localStorage.getItem("nicole-active-profile") || 0);
let running = false;

document.querySelector("#app").innerHTML = `
  <header><div><p class="eyebrow">LOCAL TEXT → KOKORO</p><h1>Nicole Screen Reader</h1></div><span id="status" class="status idle">Stopped</span></header>
  <section class="card">
    <h2>1. Screen and capture area</h2>
    <div class="grid four">
      <label>Display<select id="display"></select></label>
      <label>Left<input id="left" type="number" min="0"></label>
      <label>Top<input id="top" type="number" min="0"></label>
      <label>Width<input id="width" type="number" min="1"></label>
      <label>Height<input id="height" type="number" min="1"></label>
      <button id="selectArea" class="primary">Draw capture area</button>
      <button id="fullDisplay" class="secondary">Use full display</button>
      <button id="testCapture" class="secondary">Test capture once</button>
    </div>
    <p class="hint">Coordinates are relative to the chosen display, so this works with different resolutions and multi-monitor layouts.</p>
  </section>
  <section class="card">
    <h2>2. Keep the right voice</h2>
    <div class="grid three">
      <label>Speaker area<select id="speakerMode"><option value="all">Whole region</option><option value="left">Left side only</option><option value="right">Right side only</option></select></label>
      <label>Side split (%)<input id="splitPercent" type="number" min="1" max="99"></label>
      <label>Exclude talker / label<input id="excludedTalker" placeholder="e.g. Steve|System|Assistant"></label>
    </div>
    <div class="checks">
      <label><input id="removeMarkdownItalics" type="checkbox"> Remove <code>*italic*</code> and <code>_italic_</code> spans</label>
      <label><input id="removeItalicLines" type="checkbox"> Drop lines that are entirely italic/action text</label>
      <label><input id="keepQuotedOnly" type="checkbox"> Dialogue mode: speak quoted text only (most reliable for this layout)</label>
      <label><input id="removeBrackets" type="checkbox"> Drop bracketed stage directions</label>
    </div>
    <p class="hint">Sides are judged by where each line <strong>starts</strong>. For chats where your own messages are indented bubbles, choose <strong>Left side only</strong> and set the split just right of where replies begin (about 10%), so your messages are never read.</p>
  </section>
  <section class="card">
    <h2>3. Who is speaking?</h2>
    <div id="profileButtons" class="profile-buttons"></div>
    <details><summary>Edit voice profiles</summary><div id="profileEditor" class="profile-editor"></div></details>
  </section>
  <section class="card">
    <h2>4. Voice and output</h2>
    <div class="grid three">
      <label>Text capture<select id="textSource"><option value="native">Native text — precise and emoji-aware</option><option value="ocr">Screen OCR — games and visual text</option></select></label>
      <label>Voice<input id="voice" value="af_nicole"></label>
      <label>Language code<input id="language" value="a"></label>
      <label>Scan interval (ms)<input id="intervalMs" type="number" min="500" step="100"></label>
      <label>Audio output<select id="audioDevice"><option value="">Default speakers</option></select></label>
      <label>Tesseract command<input id="tesseractPath"></label>
    </div>
    <p class="hint"><strong>Native text</strong> reads accessible browsers and desktop apps exactly. <strong>Screen OCR</strong> reads pixels for games and inaccessible visual text. Nicole never changes mode automatically.</p>
  </section>
  <section class="card output-card">
    <div class="actions"><button id="toggle" class="primary">Start reader</button><button id="save" class="secondary">Save settings</button></div>
    <pre id="output">Ready.</pre>
  </section>
`;

const ids = Object.keys(defaults);
function getForm() {
  const next = {};
  for (const id of ids) {
    const el = document.getElementById(id);
    next[id] = el.type === "checkbox" ? el.checked : (el.type === "number" || id === "display") ? Number(el.value) : el.value;
  }
  return next;
}
function putForm() {
  for (const id of ids) {
    const el = document.getElementById(id);
    if (!el) continue;
    if (el.type === "checkbox") el.checked = Boolean(settings[id]); else el.value = settings[id];
  }
}
function applyActiveProfile() {
  if (!profiles[activeProfile]) return;
  document.getElementById("voice").value = profiles[activeProfile].voice;
  document.getElementById("language").value = profiles[activeProfile].language;
}
function log(value) { document.getElementById("output").textContent = typeof value === "string" ? value : JSON.stringify(value, null, 2); }
function setStatus(on) {
  running = on;
  const status = document.getElementById("status");
  status.textContent = on ? "Listening" : "Stopped";
  status.className = `status ${on ? "live" : "idle"}`;
  document.getElementById("toggle").textContent = on ? "Stop reader" : "Start reader";
}

function renderProfiles() {
  const buttons = document.getElementById("profileButtons");
  buttons.innerHTML = profiles.map((p, i) => `<button class="profile ${i === activeProfile ? "active" : ""}" data-profile="${i}"><span>${p.name}</span><small>${p.voice}</small></button>`).join("");
  const editor = document.getElementById("profileEditor");
  editor.innerHTML = profiles.map((p, i) => `<div class="profile-row"><input data-pname="${i}" value="${p.name}" aria-label="Profile name"><input data-pvoice="${i}" value="${p.voice}" aria-label="Kokoro voice ID"><select data-plang="${i}" aria-label="Language"><option value="a" ${p.language === "a" ? "selected" : ""}>American</option><option value="b" ${p.language === "b" ? "selected" : ""}>British</option></select></div>`).join("");
  buttons.querySelectorAll("[data-profile]").forEach(button => button.addEventListener("click", () => chooseProfile(Number(button.dataset.profile))));
  editor.querySelectorAll("input,select").forEach(input => input.addEventListener("change", () => {
    const index = Number(input.dataset.pname ?? input.dataset.pvoice ?? input.dataset.plang);
    if (input.dataset.pname !== undefined) profiles[index].name = input.value.trim() || `Profile ${index + 1}`;
    if (input.dataset.pvoice !== undefined) profiles[index].voice = input.value.trim();
    if (input.dataset.plang !== undefined) profiles[index].language = input.value;
    localStorage.setItem("nicole-profiles", JSON.stringify(profiles)); renderProfiles();
  }));
}

async function chooseProfile(index) {
  const wasRunning = running;
  if (wasRunning) { await invoke("stop_reader"); setStatus(false); }
  activeProfile = index; localStorage.setItem("nicole-active-profile", String(index));
  document.getElementById("voice").value = profiles[index].voice;
  document.getElementById("language").value = profiles[index].language;
  renderProfiles();
  log(`${profiles[index].name} selected (${profiles[index].voice}).`);
  if (wasRunning) { settings = getForm(); const startup = await invoke("start_reader", { settings }); setStatus(true); log(`${profiles[index].name} is now speaking. ${startup}`); }
}

async function probe() {
  try {
    const data = await invoke("probe_worker");
    const displays = document.getElementById("display");
    displays.innerHTML = data.displays.map((d, i) => `<option value="${i}">${i + 1}: ${d.width}×${d.height} at ${d.left},${d.top}</option>`).join("");
    const audio = document.getElementById("audioDevice");
    audio.innerHTML = `<option value="">Default speakers</option>` + data.audio_devices.map(d => `<option value="${d.id}">${d.name}</option>`).join("");
    putForm(); applyActiveProfile();
  } catch (error) { log(`Worker probe failed:\n${error}`); putForm(); }
}

document.getElementById("save").addEventListener("click", () => {
  settings = getForm(); localStorage.setItem("nicole-settings", JSON.stringify(settings)); log("Settings saved locally.");
});
document.getElementById("fullDisplay").addEventListener("click", async () => {
  const data = await invoke("probe_worker"); const d = data.displays[Number(document.getElementById("display").value)];
  document.getElementById("left").value = 0; document.getElementById("top").value = 0;
  document.getElementById("width").value = d.width; document.getElementById("height").value = d.height;
});
document.getElementById("selectArea").addEventListener("click", async () => {
  log("Taking a screen snapshot for the capture selector…");
  try {
    const preview = await invoke("preview_display", { display: Number(document.getElementById("display").value) });
    openResizableSelector(preview);
  } catch (error) { log(`Could not open selector:\n${error}`); }
});
document.getElementById("testCapture").addEventListener("click", async () => {
  log("Capturing and filtering once…");
  try { log(await invoke("test_capture", { settings: getForm() })); } catch (error) { log(`Test failed:\n${error}`); }
});
document.getElementById("toggle").addEventListener("click", async () => {
  try {
    if (running) { await invoke("stop_reader"); setStatus(false); log("Reader stopped."); }
    else { settings = getForm(); const startup = await invoke("start_reader", { settings }); setStatus(true); log(`Reader started. ${startup}`); }
  } catch (error) { setStatus(false); log(`Could not change reader state:\n${error}`); }
});

document.getElementById("textSource").addEventListener("change", async () => {
  const wasRunning = running;
  try {
    if (wasRunning) { await invoke("stop_reader"); setStatus(false); }
    settings = getForm();
    localStorage.setItem("nicole-settings", JSON.stringify(settings));
    if (wasRunning) {
      const startup = await invoke("start_reader", { settings });
      setStatus(true);
      log(startup);
    }
    log(`${settings.textSource === "native" ? "Native text" : "Screen OCR"} mode selected.${wasRunning ? " Reader restarted with a clean baseline." : ""}`);
  } catch (error) { setStatus(false); log(`Could not change capture mode:\n${error}`); }
});

function openResizableSelector(preview) {
  const modal = document.createElement("div");
  modal.className = "snapshot-modal";
  modal.innerHTML = `<div class="snapshot-panel"><div class="snapshot-head"><strong>Move and resize the purple frame</strong><div><button class="confirm primary" type="button">Use this area</button><button class="cancel secondary" type="button">Cancel</button></div></div><div class="snapshot-stage"><canvas></canvas><div class="capture-box" tabindex="0"><span class="capture-label">OCR AREA</span>${["nw","n","ne","e","se","s","sw","w"].map(name => `<i class="resize-handle ${name}" data-handle="${name}"></i>`).join("")}</div></div><p>Drag inside the frame to move it. Drag a white square or edge to resize it.</p></div>`;
  document.body.appendChild(modal);
  const stage=modal.querySelector(".snapshot-stage"), canvas=modal.querySelector("canvas"), box=modal.querySelector(".capture-box"), ctx=canvas.getContext("2d"), image=new Image();
  const close=()=>modal.remove();
  modal.querySelector(".cancel").addEventListener("click",close);
  document.addEventListener("keydown",function escape(event){if(event.key==="Escape"){close();document.removeEventListener("keydown",escape);}});
  image.onload=()=>{canvas.width=preview.preview_width;canvas.height=preview.preview_height;ctx.drawImage(image,0,0);requestAnimationFrame(()=>{const bounds=stage.getBoundingClientRect();Object.assign(box.style,{left:`${bounds.width*.2}px`,top:`${bounds.height*.2}px`,width:`${bounds.width*.6}px`,height:`${bounds.height*.6}px`});box.focus();});};
  let drag=null;
  box.addEventListener("pointerdown",event=>{event.preventDefault();const handle=event.target.dataset.handle||"move",stageRect=stage.getBoundingClientRect(),boxRect=box.getBoundingClientRect();drag={handle,x:event.clientX,y:event.clientY,left:boxRect.left-stageRect.left,top:boxRect.top-stageRect.top,width:boxRect.width,height:boxRect.height,maxWidth:stageRect.width,maxHeight:stageRect.height};box.setPointerCapture(event.pointerId);});
  box.addEventListener("pointermove",event=>{if(!drag)return;const dx=event.clientX-drag.x,dy=event.clientY-drag.y,min=40;let {left,top,width,height}=drag;if(drag.handle==="move"){left=Math.max(0,Math.min(drag.maxWidth-width,left+dx));top=Math.max(0,Math.min(drag.maxHeight-height,top+dy));}else{if(drag.handle.includes("e"))width=Math.max(min,Math.min(drag.maxWidth-left,width+dx));if(drag.handle.includes("s"))height=Math.max(min,Math.min(drag.maxHeight-top,height+dy));if(drag.handle.includes("w")){const next=Math.max(0,Math.min(left+width-min,left+dx));width+=left-next;left=next;}if(drag.handle.includes("n")){const next=Math.max(0,Math.min(top+height-min,top+dy));height+=top-next;top=next;}}Object.assign(box.style,{left:`${left}px`,top:`${top}px`,width:`${width}px`,height:`${height}px`});});
  box.addEventListener("pointerup",()=>{drag=null;});
  modal.querySelector(".confirm").addEventListener("click",()=>{const stageRect=stage.getBoundingClientRect(),boxRect=box.getBoundingClientRect(),sx=preview.screen_width/stageRect.width,sy=preview.screen_height/stageRect.height;const region={left:Math.round((boxRect.left-stageRect.left)*sx),top:Math.round((boxRect.top-stageRect.top)*sy),width:Math.round(boxRect.width*sx),height:Math.round(boxRect.height*sy)};for(const key of ["left","top","width","height"])document.getElementById(key).value=region[key];log(`Capture area selected: ${region.width}×${region.height} at ${region.left},${region.top}`);close();});
  image.src=`data:image/png;base64,${preview.image}`;
}

function openSnapshotSelector(preview) {
  const modal = document.createElement("div");
  modal.className = "snapshot-modal";
  modal.innerHTML = `<div class="snapshot-panel"><div class="snapshot-head"><strong>Drag around the text to read</strong><button type="button">Cancel</button></div><canvas></canvas><p>Drag once to choose the area. The snapshot closes automatically.</p></div>`;
  document.body.appendChild(modal);
  const canvas = modal.querySelector("canvas"), ctx = canvas.getContext("2d"), image = new Image();
  const close = () => modal.remove();
  modal.querySelector("button").addEventListener("click", close);
  document.addEventListener("keydown", function escape(event) { if (event.key === "Escape") { close(); document.removeEventListener("keydown", escape); } });
  image.onload = () => {
    canvas.width = preview.preview_width; canvas.height = preview.preview_height;
    ctx.drawImage(image, 0, 0); let start = null;
    const point = event => { const r = canvas.getBoundingClientRect(); return { x: (event.clientX-r.left)*canvas.width/r.width, y: (event.clientY-r.top)*canvas.height/r.height }; };
    canvas.addEventListener("pointerdown", event => { start = point(event); canvas.setPointerCapture(event.pointerId); });
    canvas.addEventListener("pointermove", event => { if (!start) return; const end=point(event); ctx.drawImage(image,0,0); ctx.fillStyle="#9d4edd44"; ctx.strokeStyle="#e9b7ff"; ctx.lineWidth=3; const x=Math.min(start.x,end.x),y=Math.min(start.y,end.y),w=Math.abs(end.x-start.x),h=Math.abs(end.y-start.y); ctx.fillRect(x,y,w,h); ctx.strokeRect(x,y,w,h); });
    canvas.addEventListener("pointerup", event => { if (!start) return; const end=point(event), sx=preview.screen_width/preview.preview_width, sy=preview.screen_height/preview.preview_height; const region={left:Math.round(Math.min(start.x,end.x)*sx),top:Math.round(Math.min(start.y,end.y)*sy),width:Math.round(Math.abs(end.x-start.x)*sx),height:Math.round(Math.abs(end.y-start.y)*sy)}; if(region.width<20||region.height<20){start=null;ctx.drawImage(image,0,0);return;} for(const key of ["left","top","width","height"]) document.getElementById(key).value=region[key]; log(`Capture area selected: ${region.width}×${region.height} at ${region.left},${region.top}`); close(); });
  };
  image.src = `data:image/png;base64,${preview.image}`;
}
putForm(); applyActiveProfile();
renderProfiles(); probe();
