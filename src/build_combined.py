import pathlib, re

ROOT = pathlib.Path(__file__).resolve().parent.parent
PROTO_BASE = ROOT / 'src' / 'full'
QRLIBS = ROOT / 'src' / 'qrlibs'
LITE_PATH = ROOT / 'src' / 'lite' / 'tomatis-campus-all-in-one.html'
OUT_PATH = ROOT / 'index.html'

def safe_js(txt: str) -> str:
    return re.sub(r'</script', r'<\/script', txt, flags=re.I)

def scope_css(css: str, prefix: str) -> str:
    """Scope CSS selectors under `prefix`, preserving @media, @keyframes, @supports."""
    # Remove CSS comments first to simplify parsing
    css = re.sub(r'/\*[\s\S]*?\*/', '', css)

    def scope_selector_list(sel_str: str) -> str:
        parts = []
        for s in sel_str.split(','):
            s = s.strip()
            if not s:
                continue
            if s in (':root', 'html', 'body'):
                parts.append(prefix)
            elif s.startswith('body '):
                parts.append(prefix + s[4:])
            elif s.startswith('html '):
                parts.append(prefix + s[4:])
            elif s == '*':
                parts.append(f'{prefix}, {prefix} *')
            else:
                parts.append(f'{prefix} {s}')
        return ', '.join(parts)

    def process_block(text: str) -> str:
        out = []
        i = 0
        n = len(text)
        while i < n:
            # Skip whitespace
            while i < n and text[i].isspace():
                out.append(text[i])
                i += 1
            if i >= n:
                break
            # Find next '{'
            brace = text.find('{', i)
            if brace == -1:
                out.append(text[i:])
                break
            header = text[i:brace].strip()
            # Find matching '}'
            depth = 1
            j = brace + 1
            while j < n and depth > 0:
                if text[j] == '{':
                    depth += 1
                elif text[j] == '}':
                    depth -= 1
                j += 1
            body = text[brace + 1:j - 1]
            if header.startswith('@keyframes') or header.startswith('@-webkit-keyframes'):
                out.append(f'{header}{{{body}}}')
            elif header.startswith('@media') or header.startswith('@supports'):
                out.append(f'{header}{{{process_block(body)}}}')
            elif header.startswith('@'):
                out.append(f'{header}{{{body}}}')
            else:
                out.append(f'{scope_selector_list(header)}{{{body}}}')
            i = j
        return ''.join(out)

    return process_block(css)

# 1. Read libraries
chart_js = safe_js((PROTO_BASE / 'lib' / 'chart.umd.min.js').read_text(encoding='utf-8'))
jszip_js = safe_js((PROTO_BASE / 'lib' / 'jszip.min.js').read_text(encoding='utf-8'))
data_js = safe_js((PROTO_BASE / 'data.js').read_text(encoding='utf-8'))
qrcode_js = safe_js((QRLIBS / 'qrcode.min.js').read_text(encoding='utf-8'))
jsqr_js = safe_js((QRLIBS / 'jsQR.min.js').read_text(encoding='utf-8'))
cloud_js = safe_js((ROOT / 'src' / 'cloud_bridge.js').read_text(encoding='utf-8'))

# 2. Extract and transform Lite app (tomatis-campus-all-in-one.html)
lite_raw = LITE_PATH.read_text(encoding='utf-8')
lite_style = re.search(r'<style>([\s\S]*?)</style>', lite_raw).group(1)
lite_body = re.search(r'<body>([\s\S]*?)<script>', lite_raw).group(1).strip()
lite_script = re.search(r'<script>([\s\S]*?)</script>', lite_raw).group(1)

# Scope Lite CSS
lite_css_scoped = scope_css(lite_style, '#liteRoot')

# Modify Lite HTML:
# - Add "← 主页" button in topbar (hidden in fill mode)
lite_topbar_target = '<div class="topbar-title" id="secretTitle" onclick="handleSecretTap()">视听整合快筛</div>'
assert lite_topbar_target in lite_body, "Lite topbar title not found"
lite_body = lite_body.replace(
    lite_topbar_target,
    '<div style="display:flex;align-items:center;gap:8px;"><button class="pt-mini-back lite-hide-in-fill" onclick="Portal.showHome()">← 主页</button><div class="topbar-title" id="secretTitle" onclick="handleSecretTap()">视听整合快筛</div></div>',
    1
)
# - Add Result QR Box at top of #page-result
lite_body = lite_body.replace(
    '<div id="resultBanner" class="result-banner green">',
    '<div id="liteResultQrBox" style="display:none;margin-bottom:14px;"></div>\n        <div id="resultBanner" class="result-banner green">',
    1
)
# - Add "← 主页" and "📷 扫码接收" buttons in Lite admin header, and wire Refresh to Cloud.refreshLiteAdmin
lite_adm_target = '<div class="adm-actions">'
assert lite_adm_target in lite_body, "Lite admin actions not found"
lite_body = lite_body.replace(
    lite_adm_target,
    '<div class="adm-actions">\n        <button class="adm-btn adm-btn-light" onclick="Portal.showHome()">← 主页</button>\n        <button class="adm-btn adm-btn-teal cloud-hide" onclick="Portal.openScanner(\'lite\')">📷 扫码接收</button>',
    1
)
lite_body = lite_body.replace(
    'onclick="refreshAdminData()"',
    'onclick="Cloud.refreshLiteAdmin()"',
    1
)

# Modify Lite JS:
# - Rename global `state` -> `liteState` cleanly (including spread `...state.info` / `...state.answers`!)
lite_script = re.sub(r'(?:(?<=\.\.\.)|(?<![.\w$"\']))state(?=\s*=|\.)', 'liteState', lite_script)
assert '...state.' not in lite_script and 'state.info' not in lite_script and 'state.answers' not in lite_script, "Unreplaced state reference in lite_script!"
# - Hook saveRecord() to also render Result QR card
lite_script = lite_script.replace(
    '      localStorage.setItem(STORAGE_KEY, JSON.stringify(records));',
    '      localStorage.setItem(STORAGE_KEY, JSON.stringify(records));\n      if (window.Portal && window.Portal.renderLiteResultQr) { window.Portal.renderLiteResultQr(record); }',
    1
)
# - Upgrade generateQR() to use offline qrcode lib
old_gen_qr = """    function generateQR() {
      const url = document.getElementById("qrUrlInput").value.trim();
      if (!url) { alert("请输入网页链接"); return; }
      const qrSrc = `https://api.qrserver.com/v1/create-qr-code/?size=240x240&data=${encodeURIComponent(url)}`;
      document.getElementById("qrBox").innerHTML = `
        <img src="${qrSrc}" style="max-width:200px;background:#fff;padding:8px;border-radius:8px;" />
        <div style="font-size:12px;color:#64748B;margin-top:8px;word-break:break-all;">${url}</div>
      `;
    }"""
new_gen_qr = """    function generateQR() {
      const url = document.getElementById("qrUrlInput").value.trim();
      if (!url) { alert("请输入网页链接"); return; }
      const dataUrl = Portal.makeQrDataUrl(url, 220);
      document.getElementById("qrBox").innerHTML = `
        <img src="${dataUrl}" style="max-width:220px;background:#fff;padding:8px;border-radius:8px;" />
        <div style="font-size:12px;color:#64748B;margin-top:8px;word-break:break-all;">${url}</div>
      `;
    }"""
assert old_gen_qr in lite_script, "Lite generateQR not found"
lite_script = lite_script.replace(old_gen_qr, new_gen_qr, 1)

# - Prevent Lite's `#admin` hash listener from firing when not in Lite mode
lite_script = lite_script.replace(
    'if (window.location.hash === "#admin") {\n      openAuthModal();\n    }',
    '/* handled by Portal router */',
    1
)
# - Hide #liteResultQrBox on resetApp()
lite_script = lite_script.replace(
    'goStep(0);',
    'const qrB = document.getElementById("liteResultQrBox"); if (qrB) qrB.style.display = "none";\n      goStep(0);',
    1
)
# - Prevent 5-tap admin unlock when in customer QR fill mode
lite_script = lite_script.replace(
    'if (tapCount >= 5) {',
    'if (window.PORTAL_FILL_MODE === "lite") { tapCount = 0; return; }\n      if (tapCount >= 5) {',
    1
)

# 3. Extract and transform Full app (prototype/index.html)
full_raw = (PROTO_BASE / 'index.html').read_text(encoding='utf-8')
full_style = re.search(r'<style>([\s\S]*?)</style>', full_raw).group(1)
full_body = re.search(r'<body>([\s\S]*?)<script>', full_raw).group(1).strip()
full_script = re.search(r'<body>[\s\S]*?<script>([\s\S]*?)</script>', full_raw).group(1)

full_css_scoped = scope_css(full_style, '#fullRoot')

# Modify Full HTML nav to place "← 返回首页" and "← 返回工作台" side by side on the left
full_body = full_body.replace(
    '<nav class="nav"><h1>Tomatis 儿童发展评估</h1><span class="bc" id="bc">工作台</span><span class="flex1"></span><button onclick="renderDashboard()">工作台</button></nav>',
    '<nav class="nav"><button onclick="Portal.showHome()">← 返回首页</button><button onclick="renderDashboard()">← 返回工作台</button><h1>深度评估后台</h1><span class="bc" id="bc">工作台</span><span class="flex1"></span><button onclick="Cloud.refreshFullAdmin()">🔄 刷新</button><button class="cloud-hide" onclick="Portal.openScanner(\'full\')">📷 扫码接收</button></nav>',
    1
)

# Modify Full JS:
# - Update Dashboard with Guest Fill Mode, QR Scan Receive, and Export/Import Backup
old_full_dash = """h+='</div><div class="card"><button class="btn btn-primary btn-block" onclick="showNew()">+ 新建档案</button></div>';"""
new_full_dash = """h+='</div><div class="card">'
    +'<div style="display:flex;gap:10px;flex-wrap:wrap">'
    +'<button class="btn btn-primary" style="flex:1;min-width:150px;background:#007A87" onclick="FullGuest.start(\\'local\\')">现场填写</button>'
    +'<button class="btn btn-primary" style="flex:1;min-width:150px" onclick="showNew()">+ 新建档案</button>'
    +'</div>'
    +'<div style="display:flex;gap:10px;margin-top:10px;flex-wrap:wrap">'
    +'<button class="btn btn-outline cloud-hide" style="flex:1;min-width:120px" onclick="Portal.openScanner(\\'full\\')">📷 扫码接收</button>'
    +'<button class="btn btn-outline" style="flex:1;min-width:120px" onclick="fullExportBackup()">导出备份</button>'
    +'<button class="btn btn-outline" style="flex:1;min-width:120px" onclick="fullTriggerImportBackup()">导入恢复</button>'
    +'</div>'
    +'<input type="file" id="fullBackupFileInput" accept=".json,application/json" style="display:none" onchange="fullHandleImportBackup(this)">'
    +'</div>';"""
assert old_full_dash in full_script, "Full dashboard target not found"
full_script = full_script.replace(old_full_dash, new_full_dash, 1)

# - Harden getArchives/saveArchives against restricted localStorage and sync to Cloud
full_script = full_script.replace(
    "function getArchives(){try{return JSON.parse(localStorage.getItem(STORAGE)||'[]')}catch(e){return[]}}\nfunction saveArchives(a){localStorage.setItem(STORAGE,JSON.stringify(a))}",
    "let _memArchives=null;\nfunction getArchives(){try{return JSON.parse(localStorage.getItem(STORAGE)||'[]')}catch(e){return _memArchives||[]}}\nfunction saveArchives(a){_memArchives=a;try{localStorage.setItem(STORAGE,JSON.stringify(a))}catch(e){}if(window.Cloud&&window.Cloud.onFullArchivesSaved){window.Cloud.onFullArchivesSaved(a);}}",
    1
)

# - Inject fullExportBackup / fullHandleImportBackup right after updA
full_anchor = """function updA(id,u){let a=getArchives(),i=a.findIndex(x=>x.id===id);if(i>=0){Object.assign(a[i],u);saveArchives(a);return a[i]}}"""
full_backup_js = full_anchor + """
function fullExportBackup(){
  let arcs=getArchives();
  if(!arcs.length){alert('当前没有任何档案可导出');return}
  let now=new Date(),pad=n=>String(n).padStart(2,'0');
  let stamp=`${now.getFullYear()}${pad(now.getMonth()+1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  let payload={format:'tomatis_proto_backup',version:1,exportedAt:now.toISOString(),count:arcs.length,archives:arcs};
  let blob=new Blob([JSON.stringify(payload,null,2)],{type:'application/json;charset=utf-8'});
  let url=URL.createObjectURL(blob),a=document.createElement('a');
  a.href=url;a.download=`深度评估档案备份_${stamp}.json`;document.body.appendChild(a);a.click();document.body.removeChild(a);
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function fullTriggerImportBackup(){let el=document.getElementById('fullBackupFileInput');if(el){el.value='';el.click()}}
let _fullPendingBackup=null;
function fullHandleImportBackup(input){
  let file=input.files&&input.files[0];if(!file)return;
  let reader=new FileReader();
  reader.onload=function(){
    try{
      let data=JSON.parse(reader.result);
      let list=Array.isArray(data)?data:(data&&Array.isArray(data.archives)?data.archives:null);
      if(!list){alert('文件格式不正确：未找到有效的档案数组');return}
      let valid=list.filter(x=>x&&typeof x==='object'&&x.id);
      if(!valid.length){alert('备份文件中没有有效档案记录');return}
      _fullPendingBackup={fileName:file.name,exportedAt:data.exportedAt||'',archives:valid};
      fullShowImportConfirmModal();
    }catch(e){alert('备份文件解析失败：'+e.message)}
  };
  reader.readAsText(file,'utf-8');input.value='';
}
function fullShowImportConfirmModal(){
  let pb=_fullPendingBackup;if(!pb)return;
  let names=pb.archives.map(a=>`${a.name||'未命名'}（${a.age||'?'}岁）`).slice(0,12).join('、')+(pb.archives.length>12?` 等共 ${pb.archives.length} 份`:'');
  let curCount=getArchives().length;
  let timeStr=pb.exportedAt?new Date(pb.exportedAt).toLocaleString():'未知';
  let old=document.getElementById('fullBackupModal');if(old)old.remove();
  let div=document.createElement('div');
  div.id='fullBackupModal';
  div.style.cssText='position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:9999;display:flex;align-items:center;justify-content:center;padding:16px';
  div.innerHTML=`<div style="background:#fff;border-radius:10px;max-width:480px;width:100%;padding:24px;box-shadow:0 8px 30px rgba(0,0,0,.2)">
    <h3 style="font-size:17px;color:#0C447C;margin-bottom:12px">确认导入完整版备份</h3>
    <p style="font-size:13px;margin-bottom:6px"><b>文件：</b>${pb.fileName}</p>
    <p style="font-size:13px;margin-bottom:6px"><b>备份时间：</b>${timeStr}</p>
    <p style="font-size:13px;margin-bottom:6px"><b>包含档案：</b>${pb.archives.length} 份（${names}）</p>
    <p style="font-size:12px;color:#888;margin-bottom:16px">当前浏览器已有 ${curCount} 份档案。请选择恢复方式：</p>
    <div style="display:flex;flex-direction:column;gap:8px">
      <button class="pt-btn pt-btn-primary" onclick="fullApplyImportBackup('merge')">合并导入（推荐：保留现有，新增或更新同 ID）</button>
      <button class="pt-btn pt-btn-danger" onclick="fullApplyImportBackup('replace')">完全覆盖恢复（清空当前并替换为备份）</button>
      <button class="pt-btn pt-btn-ghost" onclick="fullCloseBackupModal()">取消</button>
    </div>
  </div>`;
  document.body.appendChild(div);
}
function fullCloseBackupModal(){_fullPendingBackup=null;let el=document.getElementById('fullBackupModal');if(el)el.remove()}
function fullApplyImportBackup(mode){
  let pb=_fullPendingBackup;if(!pb)return;
  try{
    let next=[];
    if(mode==='replace'){next=pb.archives}else{let cur=getArchives(),map=new Map();cur.forEach(a=>map.set(a.id,a));pb.archives.forEach(a=>map.set(a.id,a));next=Array.from(map.values())}
    saveArchives(next);let c=pb.archives.length;fullCloseBackupModal();renderDashboard();
    alert(`导入成功！已${mode==='replace'?'覆盖恢复':'合并导入'} ${c} 份档案，当前共有 ${next.length} 份档案。`);
  }catch(e){alert('保存失败：'+e.message)}
}"""
assert full_anchor in full_script, "Full anchor not found"
full_script = full_script.replace(full_anchor, full_backup_js, 1)

# 4. Portal + Screensaver + Scanner + FullGuestFill HTML/CSS/JS
portal_css = """
/* =========================================================
   PORTAL, SCREENSAVER, SCANNER & FULL-GUEST STYLES (.pt-*)
   ========================================================= */
* { box-sizing: border-box; }
body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; background: #F0F4F8; color: #1F2937; }
.pt-mini-back {
  background: rgba(255,255,255,0.18); color: #fff; border: 1px solid rgba(255,255,255,0.3);
  border-radius: 6px; padding: 4px 10px; font-size: 12px; cursor: pointer; font-weight: 500;
}
.pt-mini-back:hover { background: rgba(255,255,255,0.28); }
body.fill-mode .lite-hide-in-fill { display: none !important; }

#portalRoot {
  min-height: 100vh;
  background: linear-gradient(160deg, #0C2D57 0%, #185FA5 48%, #007A87 100%);
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  padding: 28px 16px;
}
.pt-shell { width: 100%; max-width: 860px; }
.pt-hero { text-align: center; color: #fff; margin-bottom: 28px; }
.pt-badge {
  display: inline-block; background: rgba(255,255,255,0.16); border: 1px solid rgba(255,255,255,0.28);
  padding: 4px 14px; border-radius: 999px; font-size: 12px; letter-spacing: 0.5px; margin-bottom: 12px;
}
.pt-hero h1 { font-size: 28px; font-weight: 700; margin: 0 0 8px; letter-spacing: 0.5px; }
.pt-hero p { font-size: 14px; opacity: 0.88; margin: 0; }

.pt-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 20px; margin-bottom: 22px; }
@media (max-width: 680px) { .pt-grid { grid-template-columns: 1fr; } .pt-hero h1 { font-size: 22px; } }

.pt-entry {
  background: #fff; border-radius: 16px; padding: 26px 24px;
  box-shadow: 0 12px 32px rgba(0,0,0,0.18);
  display: flex; flex-direction: column; justify-content: space-between;
  transition: transform 0.18s ease, box-shadow 0.18s ease;
}
.pt-entry:hover { transform: translateY(-3px); box-shadow: 0 16px 38px rgba(0,0,0,0.24); }
.pt-entry-tag {
  display: inline-block; font-size: 11px; font-weight: 600; padding: 3px 10px; border-radius: 999px; margin-bottom: 10px;
}
.pt-tag-lite { background: #E6F4F5; color: #007A87; }
.pt-tag-full { background: #E6F1FB; color: #185FA5; }
.pt-entry h2 { font-size: 20px; color: #0C447C; margin: 0 0 8px; }
.pt-entry .pt-desc { font-size: 13.5px; color: #4B5563; line-height: 1.6; margin: 0 0 14px; }
.pt-meta { font-size: 12px; color: #6B7280; background: #F8FAFC; border-radius: 8px; padding: 10px 12px; margin-bottom: 16px; line-height: 1.6; }
.pt-meta b { color: #1F2937; }
.pt-entry-btns { display: flex; flex-direction: column; gap: 8px; }

.pt-tools-bar {
  background: rgba(255,255,255,0.12); border: 1px solid rgba(255,255,255,0.22);
  border-radius: 14px; padding: 16px 20px;
  display: flex; gap: 12px; flex-wrap: wrap; align-items: center; justify-content: center;
  backdrop-filter: blur(8px);
}
.pt-btn {
  padding: 10px 18px; border-radius: 8px; border: none; cursor: pointer;
  font-size: 14px; font-weight: 600; transition: opacity 0.15s, background 0.15s;
}
.pt-btn:hover { opacity: 0.92; }
.pt-btn-primary { background: #185FA5; color: #fff; }
.pt-btn-teal { background: #007A87; color: #fff; }
.pt-btn-white { background: #fff; color: #0C447C; }
.pt-btn-outline-light { background: rgba(255,255,255,0.16); color: #fff; border: 1px solid rgba(255,255,255,0.35); }
.pt-btn-ghost { background: #F3F4F6; color: #374151; }
.pt-btn-danger { background: #FEE2E2; color: #B91C1C; border: 1px solid #FCA5A5; }
.pt-btn-block { width: 100%; }

/* Modals */
.pt-modal-backdrop {
  position: fixed; inset: 0; background: rgba(15,23,42,0.62); z-index: 9500;
  display: none; align-items: center; justify-content: center; padding: 16px; overflow-y: auto;
}
.pt-modal-backdrop.open { display: flex; }
.pt-modal {
  background: #fff; border-radius: 14px; max-width: 680px; width: 100%;
  max-height: 92vh; overflow-y: auto; padding: 24px;
  box-shadow: 0 20px 50px rgba(0,0,0,0.3);
}
.pt-modal-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; border-bottom: 1px solid #E5E7EB; padding-bottom: 10px; }
.pt-modal-head h3 { margin: 0; font-size: 18px; color: #0C447C; }
.pt-close { background: none; border: none; font-size: 22px; color: #6B7280; cursor: pointer; padding: 0 6px; }
.pt-field { margin-bottom: 12px; }
.pt-field label { display: block; font-size: 13px; font-weight: 600; color: #374151; margin-bottom: 4px; }
.pt-field input, .pt-field textarea, .pt-field select {
  width: 100%; padding: 9px 12px; border: 1px solid #D1D5DB; border-radius: 8px; font-size: 14px; font-family: inherit;
}
.pt-video-wrap {
  position: relative; background: #000; border-radius: 10px; overflow: hidden; margin-bottom: 12px; display: none;
}
.pt-video-wrap video { width: 100%; max-height: 300px; display: block; object-fit: cover; }
.pt-scan-line {
  position: absolute; left: 10%; right: 10%; top: 50%; height: 2px; background: #10B981;
  box-shadow: 0 0 8px #10B981;
}

/* Full Guest Fill Wizard (#fullGuestRoot) */
#fullGuestRoot {
  min-height: 100vh; background: #F0F4F8; padding-bottom: 40px;
}
.fg-nav {
  background: linear-gradient(135deg, #0C447C, #185FA5); color: #fff;
  padding: 14px 18px; display: flex; align-items: center; justify-content: space-between;
  position: sticky; top: 0; z-index: 30; box-shadow: 0 2px 8px rgba(0,0,0,0.12);
}
.fg-nav h1 { margin: 0; font-size: 16px; font-weight: 600; }
.fg-wrap { max-width: 760px; margin: 18px auto; padding: 0 14px; }
.fg-card {
  background: #fff; border-radius: 12px; padding: 22px; margin-bottom: 16px;
  box-shadow: 0 2px 10px rgba(0,0,0,0.06);
}
.fg-card h2 { font-size: 18px; color: #0C447C; margin: 0 0 12px; padding-bottom: 8px; border-bottom: 2px solid #E6F1FB; }
.fg-pbar { height: 7px; background: #E5E7EB; border-radius: 999px; overflow: hidden; margin: 10px 0 14px; }
.fg-pbar-fill { height: 100%; background: linear-gradient(90deg, #185FA5, #10B981); transition: width 0.25s; }
.fg-tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
.fg-tab {
  padding: 5px 11px; border-radius: 999px; font-size: 12px; cursor: pointer;
  background: #F3F4F6; border: 1px solid #E5E7EB; color: #4B5563;
}
.fg-tab.act { background: #185FA5; color: #fff; border-color: #185FA5; }
.fg-tab.done { background: #ECFDF5; color: #047857; border-color: #A7F3D0; }
.fg-qitem { padding: 14px 0; border-bottom: 1px solid #F3F4F6; }
.fg-qtext { font-size: 14.5px; color: #1F2937; margin-bottom: 10px; font-weight: 500; }
.fg-scale { display: grid; grid-template-columns: repeat(11, minmax(0, 1fr)); gap: 4px; margin-bottom: 6px; }
@media (max-width: 520px) { .fg-scale { grid-template-columns: repeat(6, minmax(0, 1fr)); } }
.fg-opt {
  text-align: center; padding: 8px 2px; border-radius: 6px; border: 1px solid #D1D5DB;
  font-size: 13px; cursor: pointer; background: #fff; color: #374151; user-select: none;
}
.fg-opt.sel { background: #185FA5; color: #fff; border-color: #185FA5; font-weight: 700; }
.fg-na {
  display: inline-block; margin-top: 4px; padding: 4px 10px; border-radius: 6px;
  border: 1px solid #D1D5DB; font-size: 12px; color: #6B7280; cursor: pointer; background: #F9FAFB;
}
.fg-na.sel { background: #FEF3C7; color: #92400E; border-color: #F59E0B; font-weight: 600; }
.fg-qr-box {
  text-align: center; background: #F8FAFC; border: 2px dashed #185FA5;
  border-radius: 12px; padding: 20px; margin: 14px 0;
}
.fg-qr-box img { max-width: 280px; width: 100%; background: #fff; padding: 10px; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.08); }
body.cloud-mode .cloud-hide { display: none !important; }
"""

portal_html = """
<!-- =========================================================
     CLOUD LOGIN SCREEN (Only shown in Cloud Mode when logged out)
     ========================================================= -->
<div id="ptLoginRoot" style="display:none;min-height:100vh;background:linear-gradient(145deg,#0B274C 0%,#185FA5 52%,#007A87 100%);align-items:center;justify-content:center;padding:20px;">
  <div style="background:#fff;border-radius:16px;padding:28px 24px;width:100%;max-width:380px;box-shadow:0 16px 40px rgba(0,0,0,0.22);">
    <h2 style="margin:0 0 18px;font-size:20px;color:#0C447C;text-align:center;">儿童视听评估系统</h2>
    <div class="pt-field">
      <label>账号</label>
      <input id="ptLoginUser" autocomplete="username" placeholder="请输入登录名" onkeydown="if(event.key==='Enter')document.getElementById('ptLoginPwd').focus()" />
    </div>
    <div class="pt-field">
      <label>密码</label>
      <input id="ptLoginPwd" type="password" autocomplete="current-password" placeholder="请输入密码" onkeydown="if(event.key==='Enter')Cloud.doLogin()" />
    </div>
    <div id="ptLoginErr" style="display:none;color:#DC2626;font-size:12.5px;margin-bottom:10px;"></div>
    <button class="pt-btn pt-btn-primary pt-btn-block" style="padding:12px;" onclick="Cloud.doLogin()">登录</button>
    <div style="margin-top:16px;padding-top:12px;border-top:1px solid #E5E7EB;text-align:center;font-size:11.5px;color:#6B7280;line-height:1.65;">
      仅供教育与听觉倾听功能训练辅助参考，非临床医疗诊断<br>
      Copyright © 2026 深圳市洗耳魔文化传播有限公司版权所有 · <a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener" style="color:#6B7280;text-decoration:none;">粤ICP备15028598号-11</a>
    </div>
  </div>
</div>

<!-- =========================================================
     PORTAL HOME (DUAL-ENTRY LAUNCHER)
     ========================================================= -->
<div id="portalRoot">
  <div class="pt-shell">
    <div id="ptUserBar" style="display:none;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;color:#fff;margin-bottom:14px;padding:8px 14px;background:rgba(255,255,255,0.14);border-radius:12px;"></div>
    <div id="ptJsWarn" style="background:#FEF3C7;color:#92400E;border:1px solid #F59E0B;border-radius:10px;padding:12px 16px;margin-bottom:16px;font-size:13px;line-height:1.6;">
      <b>⚠️ 提示：当前预览器未启用脚本（常见于 iPad“文件”App 预览或微信直接点开）</b><br>
      此状态下只能看到界面、按钮无法点击。请改用：<b>① 电脑浏览器双击打开</b>；或 <b>② 部署为 https:// 网页链接后用 iPad Safari 打开（可添加到主屏幕当 App 用）</b>；或 <b>③ 使用支持本地运行 JS 的 iPad 应用（如 Documents / Koder）打开</b>。
    </div>
    <div class="pt-hero">
      <h1>儿童视听评估系统</h1>
    </div>

    <div class="pt-grid">
      <!-- Entry 1: Lite -->
      <div class="pt-entry">
        <div>
          <span class="pt-entry-tag pt-tag-lite">精简快筛</span>
          <h2>视听整合快筛</h2>
          <div class="pt-meta">
            <div>14 题 · 约 2 分钟</div>
            <div>已存记录：<b id="ptLiteCount">0</b> 份</div>
          </div>
        </div>
        <div class="pt-entry-btns">
          <button class="pt-btn pt-btn-teal pt-btn-block" onclick="Portal.openLite('audience')">现场填写</button>
          <button class="pt-btn pt-btn-ghost pt-btn-block" onclick="Portal.openLite('admin')">管理后台</button>
          <button class="pt-btn pt-btn-ghost pt-btn-block" onclick="Portal.openSingleQrModal('lite')">📱 生成快筛二维码</button>
        </div>
      </div>

      <!-- Entry 2: Full -->
      <div class="pt-entry">
        <div>
          <span class="pt-entry-tag pt-tag-full">深度评估</span>
          <h2>SR + ER 发展评估</h2>
          <div class="pt-meta">
            <div>SR 103 题 + ER 56 题</div>
            <div>已存档案：<b id="ptFullCount">0</b> 份</div>
          </div>
        </div>
        <div class="pt-entry-btns">
          <button class="pt-btn pt-btn-primary pt-btn-block" onclick="Portal.openFull('guest')">现场填写</button>
          <button class="pt-btn pt-btn-ghost pt-btn-block" onclick="Portal.openFull('dashboard')">管理后台</button>
          <button class="pt-btn pt-btn-ghost pt-btn-block" onclick="Portal.openSingleQrModal('full')">📱 生成深度二维码</button>
        </div>
      </div>
    </div>

    <div class="pt-tools-bar">
      <button class="pt-btn pt-btn-white" onclick="Portal.openScreensaverModal()">🖼 生成双码屏保</button>
      <button class="pt-btn pt-btn-outline-light" onclick="document.getElementById('ptGuideModal').classList.add('open')">📖 快速操作指南</button>
      <button class="pt-btn pt-btn-outline-light cloud-hide" onclick="Portal.openScanner('auto')">📷 扫码接收问卷</button>
    </div>
    <div style="margin-top:18px;text-align:center;font-size:12px;color:rgba(255,255,255,0.78);line-height:1.65;">
      仅供教育与听觉倾听功能训练辅助参考，非临床医疗诊断 · Copyright © 2026 深圳市洗耳魔文化传播有限公司版权所有 · <a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener" style="color:rgba(255,255,255,0.88);text-decoration:none;">粤ICP备15028598号-11</a>
    </div>
  </div>
</div>

<!-- =========================================================
     FULL GUEST FILL WIZARD (iPad Local Mode & Mobile QR Mode)
     ========================================================= -->
<div id="fullGuestRoot" style="display:none;">
  <div class="fg-nav">
    <h1 id="fgNavTitle">儿童发展问卷填写</h1>
    <span id="fgNavRight"></span>
  </div>
  <div class="fg-wrap" id="fgView"></div>
  <div style="padding:16px 12px 8px;text-align:center;font-size:11.5px;color:#6B7280;line-height:1.65;">
    仅供教育与听觉倾听功能训练辅助参考，非临床医疗诊断 · Copyright © 2026 深圳市洗耳魔文化传播有限公司版权所有 · <a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener" style="color:#6B7280;text-decoration:none;">粤ICP备15028598号-11</a>
  </div>
</div>

<!-- =========================================================
     MODAL 1: DUAL-QR IPAD SCREENSAVER GENERATOR
     ========================================================= -->
<div class="pt-modal-backdrop" id="ptScreensaverModal">
  <div class="pt-modal">
    <div class="pt-modal-head">
      <h3>生成双码屏保</h3>
      <button class="pt-close" onclick="Portal.closeModal('ptScreensaverModal')">&times;</button>
    </div>
    <div class="pt-field">
      <label>网页链接</label>
      <input id="ptPosterUrl" placeholder="https://mandel1984.github.io/TM-assessment/" oninput="Portal.drawPoster()" />
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
      <div class="pt-field">
        <label>主标题</label>
        <input id="ptPosterTitle" value="儿童视听评估" oninput="Portal.drawPoster()" />
      </div>
      <div class="pt-field">
        <label>副标题</label>
        <input id="ptPosterSub" value="扫码填写 · 完成后向老师出示结果码" oninput="Portal.drawPoster()" />
      </div>
    </div>
    <div style="text-align:center;margin:12px 0;">
      <canvas id="ptPosterCanvas" width="1200" height="1600" style="max-width:100%;max-height:420px;border-radius:10px;box-shadow:0 4px 16px rgba(0,0,0,0.15);"></canvas>
    </div>
    <div id="ptPosterLinks" style="font-size:12px;color:#4B5563;background:#F8FAFC;padding:10px 12px;border-radius:8px;margin-bottom:14px;word-break:break-all;line-height:1.7;"></div>
    <div style="display:flex;gap:10px;flex-wrap:wrap;">
      <button class="pt-btn pt-btn-primary" style="flex:1;" onclick="Portal.downloadPoster()">下载屏保图 (.png)</button>
      <button class="pt-btn pt-btn-ghost" onclick="Portal.closeModal('ptScreensaverModal')">关闭</button>
    </div>
  </div>
</div>

<!-- =========================================================
     MODAL 1B: SINGLE-QR PRESENTATION / CONFERENCE POSTER
     ========================================================= -->
<div class="pt-modal-backdrop" id="ptSingleQrModal">
  <div class="pt-modal" style="max-width:560px;">
    <div class="pt-modal-head">
      <h3 id="ptSingleQrHeading">生成专属二维码</h3>
      <button class="pt-close" onclick="Portal.closeModal('ptSingleQrModal')">&times;</button>
    </div>
    <div class="pt-field">
      <label>网页链接</label>
      <input id="ptSingleUrl" placeholder="https://assess.fit-2-learn.com.cn/" oninput="Portal.drawSingleQr()" />
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
      <div class="pt-field">
        <label>投屏标题</label>
        <input id="ptSingleTitle" oninput="Portal.drawSingleQr()" />
      </div>
      <div class="pt-field">
        <label>副标题</label>
        <input id="ptSingleSub" oninput="Portal.drawSingleQr()" />
      </div>
    </div>
    <div style="text-align:center;margin:10px 0;">
      <canvas id="ptSingleCanvas" width="1200" height="1200" style="max-width:100%;max-height:380px;border-radius:12px;box-shadow:0 4px 16px rgba(0,0,0,0.14);"></canvas>
    </div>
    <div id="ptSingleLinkBox" style="font-size:12px;color:#4B5563;background:#F8FAFC;padding:8px 12px;border-radius:8px;margin-bottom:12px;word-break:break-all;"></div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;">
      <button class="pt-btn pt-btn-primary" style="flex:1;" onclick="Portal.downloadSingleQr()">下载高清图 (.png)</button>
      <button class="pt-btn pt-btn-teal" onclick="Portal.copySingleQrLink()">复制链接</button>
      <button class="pt-btn pt-btn-ghost" onclick="Portal.closeModal('ptSingleQrModal')">关闭</button>
    </div>
  </div>
</div>

<!-- =========================================================
     MODAL 2: UNIFIED QR SCANNER & TEXT IMPORTER
     ========================================================= -->
<div class="pt-modal-backdrop" id="ptScannerModal">
  <div class="pt-modal" style="max-width:540px;">
    <div class="pt-modal-head">
      <h3>扫码接收问卷</h3>
      <button class="pt-close" onclick="Portal.closeScanner()">&times;</button>
    </div>

    <div class="pt-video-wrap" id="ptVideoWrap">
      <video id="ptScanVideo" playsinline autoplay muted></video>
      <div class="pt-scan-line"></div>
    </div>
    <canvas id="ptScanCanvas" style="display:none;"></canvas>

    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;">
      <button class="pt-btn pt-btn-primary" id="ptCamBtn" style="flex:1;" onclick="Portal.toggleCamera()">📷 摄像头扫码</button>
      <button class="pt-btn pt-btn-teal" style="flex:1;" onclick="document.getElementById('ptPhotoInput').click()">🖼 拍照识别</button>
      <input type="file" id="ptPhotoInput" accept="image/*" capture="environment" style="display:none;" onchange="Portal.decodeQrImage(this)" />
    </div>
    <div id="ptScanStatus" style="font-size:12.5px;color:#6B7280;margin-bottom:12px;"></div>

    <div class="pt-field" style="border-top:1px solid #E5E7EB;padding-top:12px;">
      <label>或粘贴结果码</label>
      <textarea id="ptPasteCode" rows="3" placeholder="粘贴 TML1: 或 TMF1: 开头的结果码"></textarea>
    </div>
    <div style="display:flex;gap:10px;">
      <button class="pt-btn pt-btn-primary" style="flex:1;" onclick="Portal.importTextCode()">确认存入</button>
      <button class="pt-btn pt-btn-ghost" onclick="Portal.closeScanner()">关闭</button>
    </div>
  </div>
</div>

<!-- =========================================================
     MODAL 3: UNIFIED ADMIN PASSWORD MODAL (LITE + FULL)
     ========================================================= -->
<div class="pt-modal-backdrop" id="ptAuthModal">
  <div class="pt-modal" style="max-width:360px;">
    <div class="pt-modal-head">
      <h3 id="ptAuthTitle">进入管理后台</h3>
      <button class="pt-close" onclick="Portal.closeModal('ptAuthModal')">&times;</button>
    </div>
    <div class="pt-field">
      <label>请输入管理密码</label>
      <input type="password" id="ptAuthInput" placeholder="密码" onkeydown="if(event.key==='Enter')Portal.confirmAdminAuth()" />
      <div id="ptAuthErr" style="display:none;color:#DC2626;font-size:12px;margin-top:6px;">密码不正确，请重试</div>
    </div>
    <div style="display:flex;gap:10px;">
      <button class="pt-btn pt-btn-primary" style="flex:1;" onclick="Portal.confirmAdminAuth()">确认进入</button>
      <button class="pt-btn pt-btn-ghost" onclick="Portal.closeModal('ptAuthModal')">取消</button>
    </div>
  </div>
</div>

<!-- =========================================================
     MODAL 4: CHANGE PASSWORD MODAL
     ========================================================= -->
<div class="pt-modal-backdrop" id="ptChangePwdModal">
  <div class="pt-modal" style="max-width:380px;">
    <div class="pt-modal-head">
      <h3>修改密码</h3>
      <button class="pt-close" onclick="Portal.closeModal('ptChangePwdModal')">&times;</button>
    </div>
    <div class="pt-field"><label>原密码</label><input type="password" id="ptOldPwd" /></div>
    <div class="pt-field"><label>新密码（至少 4 位）</label><input type="password" id="ptNewPwd" /></div>
    <div class="pt-field"><label>确认新密码</label><input type="password" id="ptNewPwd2" onkeydown="if(event.key==='Enter')Cloud.submitChangePwd()" /></div>
    <div id="ptChangePwdErr" style="display:none;color:#DC2626;font-size:12px;margin-bottom:10px;"></div>
    <div style="display:flex;gap:10px;">
      <button class="pt-btn pt-btn-primary" style="flex:1;" onclick="Cloud.submitChangePwd()">保存</button>
      <button class="pt-btn pt-btn-ghost" onclick="Portal.closeModal('ptChangePwdModal')">取消</button>
    </div>
  </div>
</div>

<!-- =========================================================
     MODAL 5: ADMIN / MANAGER USER MANAGEMENT MODAL
     ========================================================= -->
<div class="pt-modal-backdrop" id="ptUsersModal">
  <div class="pt-modal" style="max-width:640px;">
    <div class="pt-modal-head">
      <h3 id="ptUsersModalTitle">👥 账号管理</h3>
      <button class="pt-close" onclick="Portal.closeModal('ptUsersModal')">&times;</button>
    </div>
    <div style="background:#F8FAFC;border:1px solid #E5E7EB;border-radius:12px;padding:12px;margin-bottom:14px;">
      <div id="ptNewUserFormTitle" style="font-size:13px;font-weight:700;color:#0C447C;margin-bottom:8px;">新增账号</div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px;">
        <input id="ptNewUName" placeholder="登录名（字母/数字）" style="padding:8px 10px;border:1px solid #D1D5DB;border-radius:8px;font-size:13px;" />
        <input id="ptNewDName" placeholder="显示名称（如张老师/分站名）" style="padding:8px 10px;border:1px solid #D1D5DB;border-radius:8px;font-size:13px;" />
        <input id="ptNewUPwd" type="password" placeholder="初始密码（至少4位）" style="padding:8px 10px;border:1px solid #D1D5DB;border-radius:8px;font-size:13px;" />
        <select id="ptNewURole" onchange="Cloud.onNewRoleChange()" style="padding:8px 10px;border:1px solid #D1D5DB;border-radius:8px;font-size:13px;">
          <option value="staff">普通账号（老师）</option>
          <option value="manager">机构主管（可建下级）</option>
          <option value="admin">总部管理员</option>
        </select>
        <select id="ptNewUParent" style="grid-column:span 2;padding:8px 10px;border:1px solid #D1D5DB;border-radius:8px;font-size:13px;">
          <option value="">直属总部（无上级）</option>
        </select>
      </div>
      <button class="pt-btn pt-btn-primary pt-btn-block" style="padding:9px;font-size:13px;" onclick="Cloud.createUser()">+ 新增账号</button>
    </div>
    <div id="ptUsersList"></div>
  </div>
</div>

<!-- =========================================================
     MODAL 6: QUICK OPERATION GUIDE (FOR NEW OPERATORS)
     ========================================================= -->
<div class="pt-modal-backdrop" id="ptGuideModal">
  <div class="pt-modal" style="max-width:660px;">
    <div class="pt-modal-head">
      <h3>📖 儿童视听评估系统 · 快速操作指南</h3>
      <button class="pt-close" onclick="Portal.closeModal('ptGuideModal')">&times;</button>
    </div>
    <div style="font-size:13.5px;color:#374151;line-height:1.75;max-height:70vh;overflow-y:auto;padding-right:4px;">
      <div style="background:#F0F9FF;border-left:4px solid #185FA5;padding:10px 14px;border-radius:6px;margin-bottom:14px;">
        <b>一、两套问卷如何选择？</b><br>
        • <b>精简快筛（14 题 · 约 2 分钟）</b>：适合讲座会场、初次到访快速排查，提交后立即出红/黄/绿灯评级与四维雷达图。<br>
        • <b>深度评估（SR 103 题 + 可选 ER 56 题）</b>：适合建档与系统评估；家长填完 SR 后可选择继续填 ER 或直接提交，支持历次问卷按时间顺序对比。
      </div>

      <div style="background:#F8FAFC;border:1px solid #E5E7EB;padding:10px 14px;border-radius:8px;margin-bottom:12px;">
        <b>二、方式 1：现场用 iPad / 电脑给家长填写</b><br>
        1. 登录后在首页点击对应卡片的 <b>「现场填写」</b>，把设备交给家长作答。<br>
        2. 家长提交后，数据<b>自动同步到当前账号后台</b>，左上角 <b>「← 主页」</b> 可返回首页。<br>
        3. <i>防误看保护</i>：家长即使退回首页，点「管理后台」也必须重新输入当前账号密码才能进入。
      </div>

      <div style="background:#F8FAFC;border:1px solid #E5E7EB;padding:10px 14px;border-radius:8px;margin-bottom:12px;">
        <b>三、方式 2：二维码扫码填写（免回扫自动入库）</b><br>
        • <b>会场大屏投屏</b>：点击快筛或深度卡片里的 <b>「📱 生成快筛/深度二维码」</b>，可自定义会场标题并下载高清大图（1200×1200）投屏，参会家长微信扫码填写后全部自动汇总到你的后台。<br>
        • <b>iPad 锁屏壁纸</b>：点击首页 <b>「🖼 生成双码屏保」</b>，下载双码海报设为 iPad 锁屏壁纸，家长进门扫码即填。<br>
        • <i>提示</i>：每个账号生成的二维码都自动绑定本账号，客户无需登录，提交即自动归档。
      </div>

      <div style="background:#F8FAFC;border:1px solid #E5E7EB;padding:10px 14px;border-radius:8px;margin-bottom:12px;">
        <b>四、在管理后台查看、统计与导出数据</b><br>
        1. 点击首页对应卡片的 <b>「管理后台」</b> 并输入密码进入，点右上角 <b>「🔄 刷新」</b> 获取最新提交。<br>
        2. <b>快筛后台</b>：支持按 <b>当天 / 近 7 天 / 近 30 天 / 自定义日期</b> 及归属账号查看统计分析、单人报告、隐藏/删除记录、导出 CSV 表格与 JSON 备份。<br>
        3. <b>深度后台</b>：支持按日期与归属账号筛选客户档案、查看评估报告、复测录入与历次评估对比、隐藏/删除档案与备份恢复。
      </div>

      <div style="background:#F8FAFC;border:1px solid #E5E7EB;padding:10px 14px;border-radius:8px;margin-bottom:6px;">
        <b>五、账号与下级管理（机构主管 / 管理员）</b><br>
        • <b>机构主管账号</b>可点击顶部 <b>「👥 下级账号管理」</b> 为各站点/老师创建下级账号、改名、重置密码或禁用。<br>
        • 下级账号只看自己名下数据；机构主管可在后台查看<b>自己及所有下级账号</b>的数据，并支持按具体下级账号筛选。<br>
        • 建议首次登录后点击顶部 <b>「改密码」</b> 修改初始密码；在 iPad Safari 点「分享 → 添加到主屏幕」可全屏像 App 一样使用。
      </div>
    </div>
    <div style="margin-top:14px;text-align:right;">
      <button class="pt-btn pt-btn-primary" onclick="Portal.closeModal('ptGuideModal')">我知道了</button>
    </div>
  </div>
</div>
"""

portal_js = r"""
/* =========================================================
   PORTAL ROUTER, OFFLINE QR CODEC, SCREENSAVER & FULL GUEST
   ========================================================= */
window.PORTAL_FILL_MODE = null; // 'lite' | 'full' | null

window.Portal = (function() {
  const FULL_ADMIN_PWD = '2026';

  function utf8ToBinaryStr(str) {
    return unescape(encodeURIComponent(str));
  }

  function makeQrMatrix(text, ecLevel) {
    const qr = qrcode(0, ecLevel || 'L');
    qr.addData(utf8ToBinaryStr(text), 'Byte');
    qr.make();
    return qr;
  }

  function makeQrDataUrl(text, sizePx, ecLevel) {
    const qr = makeQrMatrix(text, ecLevel || 'L');
    const count = qr.getModuleCount();
    const quiet = 4;
    const total = count + quiet * 2;
    const scale = Math.max(2, Math.floor((sizePx || 280) / total));
    const dim = total * scale;
    const canvas = document.createElement('canvas');
    canvas.width = dim;
    canvas.height = dim;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#FFFFFF';
    ctx.fillRect(0, 0, dim, dim);
    ctx.fillStyle = '#111827';
    for (let r = 0; r < count; r++) {
      for (let c = 0; c < count; c++) {
        if (qr.isDark(r, c)) {
          ctx.fillRect((c + quiet) * scale, (r + quiet) * scale, scale, scale);
        }
      }
    }
    return canvas.toDataURL('image/png');
  }

  function drawQrOnCanvas(ctx, text, x, y, boxSize) {
    const qr = makeQrMatrix(text, 'M');
    const count = qr.getModuleCount();
    const quiet = 3;
    const total = count + quiet * 2;
    const cell = boxSize / total;
    ctx.fillStyle = '#FFFFFF';
    ctx.fillRect(x, y, boxSize, boxSize);
    ctx.fillStyle = '#0F172A';
    for (let r = 0; r < count; r++) {
      for (let c = 0; c < count; c++) {
        if (qr.isDark(r, c)) {
          ctx.fillRect(x + (c + quiet) * cell, y + (r + quiet) * cell, Math.ceil(cell), Math.ceil(cell));
        }
      }
    }
  }

  // ---- Compact Codec: Lite (TML1:) ----
  const LITE_VALS = [0, 2.5, 5, 7.5, 10];
  function encodeLiteRecord(rec) {
    let safetyMask = 0;
    const safetyStr = rec.safety || '';
    SAFETY_ITEMS.forEach((s, i) => { if (safetyStr.includes(s)) safetyMask |= (1 << i); });
    let ansStr = '';
    for (let i = 1; i <= 14; i++) {
      const v = rec.answers ? rec.answers['Q' + i] : undefined;
      const idx = LITE_VALS.indexOf(Number(v));
      ansStr += idx >= 0 ? String(idx) : '_';
    }
    const arr = [
      rec.parentName || '',
      rec.department || '',
      rec.phone || '',
      rec.grade || '',
      rec.concern || '',
      safetyMask,
      ansStr
    ];
    return 'TML1:' + JSON.stringify(arr);
  }

  function decodeLiteCode(codeStr) {
    const arr = JSON.parse(codeStr.slice(5));
    if (!Array.isArray(arr) || arr.length < 7) throw new Error('精简版数据格式不完整');
    const [parentName, department, phone, grade, concern, safetyMask, ansStr] = arr;
    const answers = {};
    for (let i = 1; i <= 14; i++) {
      const ch = ansStr[i - 1];
      if (ch >= '0' && ch <= '4') answers['Q' + i] = LITE_VALS[Number(ch)];
    }
    const safetyList = [];
    SAFETY_ITEMS.forEach((s, i) => { if (safetyMask & (1 << i)) safetyList.push(s); });
    const avgOf = ids => {
      const vals = ids.map(id => Number(answers[id] ?? 0));
      return Number((vals.reduce((a, b) => a + b, 0) / vals.length).toFixed(1));
    };
    const scores = {
      auditory: avgOf(['Q1', 'Q2', 'Q3', 'Q4']),
      audiovisual: avgOf(['Q5', 'Q6', 'Q7', 'Q8']),
      emotion: avgOf(['Q9', 'Q10', 'Q11', 'Q12']),
      coord: avgOf(['Q13', 'Q14'])
    };
    const overall = Number(((scores.auditory + scores.audiovisual + scores.emotion + scores.coord) / 4).toFixed(1));
    const maxDim = Math.max(scores.auditory, scores.audiovisual, scores.emotion, scores.coord);
    const q9 = Number(answers.Q9 ?? 0);
    let level = 'green';
    if (maxDim >= 6.1 || q9 >= 7.5 || overall >= 5.5) level = 'red';
    else if (maxDim >= 3.1 || overall >= 3.1) level = 'yellow';
    return {
      id: Date.now(),
      time: new Date().toLocaleString('zh-CN'),
      parentName, department, phone, grade, concern,
      ...scores, overall, level,
      safety: safetyList.join('；') || '无',
      answers
    };
  }

  // ---- Compact Codec: Full (TMF1:) ----
  function valToChar(v) {
    if (v === undefined || v === null) return '_';
    if (v === -1) return 'X';
    if (v === 10) return 'A';
    if (v >= 0 && v <= 9) return String(Math.round(v));
    return '_';
  }
  function charToVal(ch) {
    if (ch === 'X') return -1;
    if (ch === 'A') return 10;
    if (ch >= '0' && ch <= '9') return Number(ch);
    return undefined;
  }
  function getOrderedItemIds(code) {
    return getDims(code).flatMap(d => d.items.map(it => it.id));
  }
  function encodeFullGuest(g) {
    const h = g.history || emptyHistory();
    const n = h.neuro || {}, tv = h.tinnitusVertigo || {}, e = h.ear || {};
    const nm = (n.epilepsy?1:0)|(n.encephalopathy?2:0)|(n.cerebralPalsy?4:0)|(n.stroke?8:0)|(n.other?16:0);
    const tm = (tv.tinnitus?1:0)|(tv.vertigo?2:0);
    const em = (e.otitisMedia?1:0)|(e.surgery?2:0)|(e.hearingLoss?4:0)|(e.other?8:0);
    const srIds = getOrderedItemIds('SR');
    const erIds = getOrderedItemIds('ER');
    const srStr = srIds.map(id => valToChar(g.srAnswers[id])).join('');
    const hasEr = Object.keys(g.erAnswers || {}).length > 0;
    const obj = {
      n: g.name || '',
      a: Number(g.age) || 0,
      g: g.gender || '男',
      c: (g.complaint || '').slice(0, 180),
      h: [nm, (n.desc || '').slice(0, 60), tm, (tv.desc || '').slice(0, 60), em, (e.desc || '').slice(0, 60)],
      s: srStr
    };
    if (hasEr) {
      obj.e = erIds.map(id => valToChar(g.erAnswers[id])).join('');
    }
    return 'TMF1:' + JSON.stringify(obj);
  }

  function decodeFullCode(codeStr) {
    const obj = JSON.parse(codeStr.slice(5));
    if (!obj || !obj.n) throw new Error('完整版数据格式不完整');
    const [nm, nd, tm, td, em, ed] = obj.h || [0, '', 0, '', 0, ''];
    const hist = {
      neuro: { epilepsy: !!(nm&1), encephalopathy: !!(nm&2), cerebralPalsy: !!(nm&4), stroke: !!(nm&8), other: !!(nm&16), desc: nd || '' },
      tinnitusVertigo: { tinnitus: !!(tm&1), vertigo: !!(tm&2), desc: td || '' },
      ear: { otitisMedia: !!(em&1), surgery: !!(em&2), hearingLoss: !!(em&4), other: !!(em&8), desc: ed || '' }
    };
    const srAns = {}, erAns = {}, merged = {};
    const srIds = getOrderedItemIds('SR');
    const erIds = getOrderedItemIds('ER');
    if (typeof obj.s === 'string') {
      srIds.forEach((id, i) => { const v = charToVal(obj.s[i]); if (v !== undefined) { srAns[id] = v; merged[id] = v; } });
    }
    if (typeof obj.e === 'string') {
      erIds.forEach((id, i) => { const v = charToVal(obj.e[i]); if (v !== undefined) { erAns[id] = v; merged[id] = v; } });
    }
    const now = new Date().toISOString();
    const subs = [];
    if (Object.keys(srAns).length) subs.push({ id: 'sub_sr_' + Date.now(), code: 'SR', answers: srAns, status: 'done', ts: now });
    if (Object.keys(erAns).length) subs.push({ id: 'sub_er_' + (Date.now() + 1), code: 'ER', answers: erAns, status: 'done', ts: now });
    const arc = {
      id: 'a' + Date.now(),
      name: obj.n,
      age: Number(obj.a) || 0,
      gender: obj.g || '男',
      complaint: obj.c || '',
      history: hist,
      answers: merged,
      submissions: subs,
      created: now
    };
    arc.report = genReport(arc);
    arc.assessments = [{ ts: now, answers: JSON.parse(JSON.stringify(merged)), report: arc.report }];
    return arc;
  }

  // ---- Render Lite Result QR Box (or Auto-Sync Cloud Confirmation) ----
  async function renderLiteResultQr(rec) {
    const box = document.getElementById('liteResultQrBox');
    if (!box) return;
    const isFill = window.PORTAL_FILL_MODE === 'lite';
    if (window.Cloud && window.Cloud.isEnabled()) {
      box.style.display = 'block';
      box.innerHTML = `<div style="background:#fff;border:1.5px solid #007A87;border-radius:14px;padding:14px;text-align:center;color:#007A87;font-size:14px;font-weight:600;">正在同步数据至后台...</div>`;
      const res = await window.Cloud.submitLiteRecord(rec);
      if (res && res.ok) {
        box.innerHTML = `
          <div style="background:#ECFDF5;border:1.5px solid #10B981;border-radius:14px;padding:14px;text-align:center;">
            <div style="font-size:15px;font-weight:700;color:#047857;">✅ 已自动提交至后台${res.ownerName ? '（' + res.ownerName + '）' : ''}</div>
          </div>
        `;
        return;
      }
    }
    const code = encodeLiteRecord(rec);
    const dataUrl = makeQrDataUrl(code, 260, 'L');
    box.style.display = 'block';
    box.innerHTML = `
      <div style="background:#fff;border:2px solid #007A87;border-radius:14px;padding:16px;text-align:center;box-shadow:0 4px 14px rgba(0,122,135,0.12);">
        <div style="font-size:15px;font-weight:700;color:#007A87;margin-bottom:8px;">${isFill ? '请向老师出示结果二维码' : '结果二维码（已存本机）'}</div>
        <img src="${dataUrl}" style="max-width:220px;width:100%;border-radius:8px;border:1px solid #E5E7EB;padding:6px;background:#fff;" />
        <div style="margin-top:10px;">
          <button class="pt-btn pt-btn-ghost" style="font-size:12px;padding:6px 14px;" onclick="Portal.copyCodeText(this)" data-code="${code.replace(/"/g, '&quot;')}">复制结果码</button>
        </div>
      </div>
    `;
  }

  function copyCodeText(btn) {
    const code = btn.getAttribute('data-code') || '';
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(code).then(() => alert('结果码已复制！可微信发送给现场老师粘贴导入。'), () => prompt('请长按复制下方结果码：', code));
    } else {
      prompt('请长按复制下方结果码：', code);
    }
  }

  // ---- Navigation / View Switching ----
  function hideAllRoots() {
    ['portalRoot', 'liteRoot', 'fullRoot', 'fullGuestRoot'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.style.display = 'none';
    });
  }

  function updatePortalCounts() {
    try {
      const l = JSON.parse(localStorage.getItem('tomatis_campus_screening_records_v1') || '[]');
      const f = JSON.parse(localStorage.getItem('tomatis_proto') || '[]');
      const elL = document.getElementById('ptLiteCount');
      const elF = document.getElementById('ptFullCount');
      if (elL) elL.textContent = Array.isArray(l) ? l.length : 0;
      if (elF) elF.textContent = Array.isArray(f) ? f.length : 0;
    } catch (e) {}
  }

  function showHome() {
    window.PORTAL_FILL_MODE = null;
    document.body.classList.remove('fill-mode');
    hideAllRoots();
    updatePortalCounts();
    document.getElementById('portalRoot').style.display = 'flex';
    window.scrollTo({ top: 0 });
  }

  let pendingAdminTarget = null;
  function requestAdminAuth(target) {
    pendingAdminTarget = target;
    document.getElementById('ptAuthTitle').textContent = target === 'lite' ? '精简快筛 · 管理后台' : '深度评估 · 管理后台';
    document.getElementById('ptAuthInput').value = '';
    document.getElementById('ptAuthErr').style.display = 'none';
    document.getElementById('ptAuthModal').classList.add('open');
    setTimeout(() => document.getElementById('ptAuthInput').focus(), 60);
  }

  async function confirmAdminAuth() {
    const val = (document.getElementById('ptAuthInput').value || '').trim();
    let ok = false;
    if (window.Cloud && window.Cloud.isEnabled() && window.Cloud.getUser()) {
      try {
        await window.Cloud.verifyCurrentPassword(val);
        ok = true;
      } catch (e) {
        ok = false;
      }
    } else {
      ok = (val === FULL_ADMIN_PWD);
    }
    if (ok) {
      closeModal('ptAuthModal');
      const target = pendingAdminTarget;
      pendingAdminTarget = null;
      if (target === 'lite') {
        if (window.Cloud && window.Cloud.isEnabled()) await window.Cloud.syncLite();
        openLite('admin', true);
      } else if (target === 'full') {
        if (window.Cloud && window.Cloud.isEnabled()) await window.Cloud.syncFull();
        openFull('dashboard', true);
      }
    } else {
      document.getElementById('ptAuthErr').style.display = 'block';
      document.getElementById('ptAuthInput').select();
    }
  }

  function openLite(sub, skipAuth) {
    if (sub === 'admin' && !skipAuth) {
      requestAdminAuth('lite');
      return;
    }
    hideAllRoots();
    document.getElementById('liteRoot').style.display = 'block';
    if (sub === 'admin') {
      enterAdmin();
    } else {
      document.getElementById('adminApp').style.display = 'none';
      document.getElementById('audienceApp').style.display = 'flex';
      resetApp();
    }
    window.scrollTo({ top: 0 });
  }

  function openFull(sub, skipAuth) {
    if (sub !== 'guest' && !skipAuth) {
      requestAdminAuth('full');
      return;
    }
    hideAllRoots();
    if (sub === 'guest') {
      FullGuest.start('local');
    } else {
      document.getElementById('fullRoot').style.display = 'block';
      renderDashboard();
    }
    window.scrollTo({ top: 0 });
  }

  // ---- Screensaver Poster Modal ----
  function openScreensaverModal() {
    const inp = document.getElementById('ptPosterUrl');
    if (!inp.value && window.location.href.startsWith('http')) {
      inp.value = window.location.href.split('?')[0].split('#')[0];
    }
    const subInp = document.getElementById('ptPosterSub');
    if (window.Cloud && window.Cloud.isEnabled() && subInp && subInp.value.includes('结果码')) {
      subInp.value = '微信或相机扫码填写 · 完成后自动提交';
    }
    document.getElementById('ptScreensaverModal').classList.add('open');
    drawPoster();
  }

  function drawPoster() {
    const rawUrl = (document.getElementById('ptPosterUrl').value || '').trim();
    const base = rawUrl ? rawUrl.split('?')[0].split('#')[0] : 'https://assess.fit-2-learn.com.cn/';
    const cu = window.Cloud && window.Cloud.isEnabled() ? window.Cloud.getUser() : null;
    const ownerSuffix = cu ? ('&u=' + encodeURIComponent(cu.username)) : '';
    const liteUrl = base + '?mode=lite&fill=1' + ownerSuffix;
    const fullUrl = base + '?mode=full&fill=1' + ownerSuffix;
    const title = (document.getElementById('ptPosterTitle').value || '儿童视听评估').trim();
    const sub = (document.getElementById('ptPosterSub').value || (cu ? '微信或相机扫码填写 · 完成后自动提交' : '微信或相机扫码填写')).trim();

    document.getElementById('ptPosterLinks').innerHTML =
      (cu ? `<div><b>当前归属账号：</b>${cu.display_name}（${cu.username}）</div>` : '')
      + `<div><b>精简版扫码链接：</b>${liteUrl}</div><div><b>完整版扫码链接：</b>${fullUrl}</div>`;

    const canvas = document.getElementById('ptPosterCanvas');
    const ctx = canvas.getContext('2d');
    const W = canvas.width, H = canvas.height;

    // Background gradient
    const grad = ctx.createLinearGradient(0, 0, W, H);
    grad.addColorStop(0, '#0B274C');
    grad.addColorStop(0.55, '#185FA5');
    grad.addColorStop(1, '#007A87');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, H);

    // Decorative circles
    ctx.fillStyle = 'rgba(255,255,255,0.06)';
    ctx.beginPath(); ctx.arc(160, 180, 260, 0, Math.PI * 2); ctx.fill();
    ctx.beginPath(); ctx.arc(W - 120, H - 180, 320, 0, Math.PI * 2); ctx.fill();

    // Header text
    ctx.fillStyle = '#FFFFFF';
    ctx.textAlign = 'center';
    ctx.font = 'bold 58px "PingFang SC", "Microsoft YaHei", sans-serif';
    ctx.fillText(title, W / 2, 165);
    ctx.fillStyle = 'rgba(255,255,255,0.88)';
    ctx.font = '28px "PingFang SC", "Microsoft YaHei", sans-serif';
    ctx.fillText(sub, W / 2, 225);

    // Helper for rounded card
    function roundRect(x, y, w, h, r) {
      ctx.beginPath();
      ctx.moveTo(x + r, y);
      ctx.arcTo(x + w, y, x + w, y + h, r);
      ctx.arcTo(x + w, y + h, x, y + h, r);
      ctx.arcTo(x, y + h, x, y, r);
      ctx.arcTo(x, y, x + w, y, r);
      ctx.closePath();
    }

    // Two cards side by side
    const cardW = 500, cardH = 980, gap = 56;
    const startX = (W - (cardW * 2 + gap)) / 2;
    const cardY = 300;

    const cards = [
      { x: startX, tag: '精简版 · 快速筛查', tagBg: '#E6F4F5', tagFg: '#007A87', name: '视听整合快筛', desc: '14 题 · 约 2 分钟完成', note: '适合初访快速了解听觉专注与读写状态', url: liteUrl },
      { x: startX + cardW + gap, tag: '完整版 · 深度评估', tagBg: '#E6F1FB', tagFg: '#185FA5', name: 'SR + ER 全面评估', desc: 'SR 103 题 + ER 56 题（可选）', note: '适合建档与制定专业发展支持方案', url: fullUrl }
    ];

    cards.forEach(c => {
      ctx.fillStyle = '#FFFFFF';
      roundRect(c.x, cardY, cardW, cardH, 32);
      ctx.fill();

      // Tag pill
      ctx.fillStyle = c.tagBg;
      roundRect(c.x + 110, cardY + 46, 280, 48, 24);
      ctx.fill();
      ctx.fillStyle = c.tagFg;
      ctx.font = 'bold 24px "PingFang SC", "Microsoft YaHei", sans-serif';
      ctx.fillText(c.tag, c.x + cardW / 2, cardY + 79);

      // Card title
      ctx.fillStyle = '#0C447C';
      ctx.font = 'bold 42px "PingFang SC", "Microsoft YaHei", sans-serif';
      ctx.fillText(c.name, c.x + cardW / 2, cardY + 155);

      ctx.fillStyle = '#4B5563';
      ctx.font = '24px "PingFang SC", "Microsoft YaHei", sans-serif';
      ctx.fillText(c.desc, c.x + cardW / 2, cardY + 205);

      // QR frame
      const qrSize = 380;
      const qrX = c.x + (cardW - qrSize) / 2;
      const qrY = cardY + 250;
      ctx.strokeStyle = '#E5E7EB';
      ctx.lineWidth = 4;
      roundRect(qrX - 16, qrY - 16, qrSize + 32, qrSize + 32, 20);
      ctx.stroke();
      drawQrOnCanvas(ctx, c.url, qrX, qrY, qrSize);

      // Bottom prompt
      ctx.fillStyle = '#1F2937';
      ctx.font = 'bold 26px "PingFang SC", "Microsoft YaHei", sans-serif';
      ctx.fillText('请用微信 / 相机扫码', c.x + cardW / 2, cardY + 715);

      ctx.fillStyle = '#6B7280';
      ctx.font = '22px "PingFang SC", "Microsoft YaHei", sans-serif';
      ctx.fillText(c.note, c.x + cardW / 2, cardY + 765);

      ctx.fillStyle = c.tagFg;
      ctx.font = 'bold 22px "PingFang SC", "Microsoft YaHei", sans-serif';
      ctx.fillText(cu ? '填写完成后自动提交' : '提交后向老师出示结果二维码', c.x + cardW / 2, cardY + 860);
    });

    // Footer
    ctx.fillStyle = 'rgba(255,255,255,0.85)';
    ctx.font = '26px "PingFang SC", "Microsoft YaHei", sans-serif';
    ctx.fillText(cu ? ('儿童发展评估中心 · ' + cu.display_name + '专属二维码') : '儿童发展与视听整合评估中心', W / 2, H - 95);
  }

  function downloadPoster() {
    const canvas = document.getElementById('ptPosterCanvas');
    const a = document.createElement('a');
    a.href = canvas.toDataURL('image/png');
    a.download = 'iPad双码屏保海报.png';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }

  // ---- Single QR Poster Modal (Conference / Big Screen) ----
  let singleQrType = 'lite';
  let singleQrTargetUrl = '';

  function openSingleQrModal(type) {
    singleQrType = type === 'full' ? 'full' : 'lite';
    const cu = window.Cloud && window.Cloud.isEnabled() ? window.Cloud.getUser() : null;
    document.getElementById('ptSingleQrHeading').textContent =
      singleQrType === 'lite' ? '精简快筛 · 专属二维码' : '深度评估 · 专属二维码';
    const urlInp = document.getElementById('ptSingleUrl');
    if (!urlInp.value && window.location.href.startsWith('http')) {
      urlInp.value = window.location.href.split('?')[0].split('#')[0];
    }
    document.getElementById('ptSingleTitle').value =
      singleQrType === 'lite' ? '视听整合快速筛查' : 'SR + ER 深度评估';
    document.getElementById('ptSingleSub').value =
      cu ? '微信扫码填写 · 完成后自动提交' : '微信扫码填写';
    document.getElementById('ptSingleQrModal').classList.add('open');
    drawSingleQr();
  }

  function drawSingleQr() {
    const rawUrl = (document.getElementById('ptSingleUrl').value || '').trim();
    const base = rawUrl ? rawUrl.split('?')[0].split('#')[0] : 'https://assess.fit-2-learn.com.cn/';
    const cu = window.Cloud && window.Cloud.isEnabled() ? window.Cloud.getUser() : null;
    const ownerSuffix = cu ? ('&u=' + encodeURIComponent(cu.username)) : '';
    singleQrTargetUrl = base + '?mode=' + singleQrType + '&fill=1' + ownerSuffix;

    const title = (document.getElementById('ptSingleTitle').value || '').trim();
    const sub = (document.getElementById('ptSingleSub').value || '').trim();
    document.getElementById('ptSingleLinkBox').innerHTML =
      (cu ? `<div><b>数据归属：</b>${cu.display_name}（${cu.username}）</div>` : '')
      + `<div><b>扫码链接：</b>${singleQrTargetUrl}</div>`;

    const canvas = document.getElementById('ptSingleCanvas');
    const ctx = canvas.getContext('2d');
    const W = canvas.width, H = canvas.height;
    const isLite = singleQrType === 'lite';

    const grad = ctx.createLinearGradient(0, 0, W, H);
    if (isLite) {
      grad.addColorStop(0, '#0B3B49');
      grad.addColorStop(1, '#007A87');
    } else {
      grad.addColorStop(0, '#0B274C');
      grad.addColorStop(1, '#185FA5');
    }
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, H);

    // White center card
    function rr(x, y, w, h, r) {
      ctx.beginPath();
      ctx.moveTo(x + r, y);
      ctx.arcTo(x + w, y, x + w, y + h, r);
      ctx.arcTo(x + w, y + h, x, y + h, r);
      ctx.arcTo(x, y + h, x, y, r);
      ctx.arcTo(x, y, x + w, y, r);
      ctx.closePath();
    }
    ctx.fillStyle = '#FFFFFF';
    rr(90, 90, W - 180, H - 180, 36);
    ctx.fill();

    ctx.textAlign = 'center';
    ctx.fillStyle = isLite ? '#007A87' : '#0C447C';
    ctx.font = 'bold 54px "PingFang SC", "Microsoft YaHei", sans-serif';
    ctx.fillText(title, W / 2, 200);

    ctx.fillStyle = '#4B5563';
    ctx.font = '28px "PingFang SC", "Microsoft YaHei", sans-serif';
    ctx.fillText(sub, W / 2, 256);

    const qrSize = 620;
    const qrX = (W - qrSize) / 2;
    const qrY = 300;
    ctx.strokeStyle = '#E5E7EB';
    ctx.lineWidth = 4;
    rr(qrX - 18, qrY - 18, qrSize + 36, qrSize + 36, 22);
    ctx.stroke();
    drawQrOnCanvas(ctx, singleQrTargetUrl, qrX, qrY, qrSize);

    ctx.fillStyle = '#111827';
    ctx.font = 'bold 30px "PingFang SC", "Microsoft YaHei", sans-serif';
    ctx.fillText('请用微信 / 相机扫描上方二维码', W / 2, 1005);

    if (cu) {
      ctx.fillStyle = '#6B7280';
      ctx.font = '24px "PingFang SC", "Microsoft YaHei", sans-serif';
      ctx.fillText('归属账号：' + cu.display_name, W / 2, 1055);
    }
  }

  function downloadSingleQr() {
    const canvas = document.getElementById('ptSingleCanvas');
    const a = document.createElement('a');
    a.href = canvas.toDataURL('image/png');
    a.download = (singleQrType === 'lite' ? '精简快筛二维码' : '深度评估二维码') + '.png';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }

  function copySingleQrLink() {
    if (!singleQrTargetUrl) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(singleQrTargetUrl).then(() => alert('扫码链接已复制'), () => prompt('请复制链接：', singleQrTargetUrl));
    } else {
      prompt('请复制链接：', singleQrTargetUrl);
    }
  }

  // ---- Unified QR Scanner & Importer ----
  let scanStream = null;
  let scanRaf = null;
  let scanTargetHint = 'auto';

  function openScanner(hint) {
    scanTargetHint = hint || 'auto';
    document.getElementById('ptPasteCode').value = '';
    document.getElementById('ptScanStatus').textContent = '';
    document.getElementById('ptScannerModal').classList.add('open');
  }

  function stopCamera() {
    if (scanRaf) { cancelAnimationFrame(scanRaf); scanRaf = null; }
    if (scanStream) { scanStream.getTracks().forEach(t => t.stop()); scanStream = null; }
    document.getElementById('ptVideoWrap').style.display = 'none';
    document.getElementById('ptCamBtn').textContent = '📷 摄像头扫码';
  }

  function closeScanner() {
    stopCamera();
    document.getElementById('ptScannerModal').classList.remove('open');
  }

  function closeModal(id) {
    document.getElementById(id).classList.remove('open');
  }

  async function toggleCamera() {
    if (scanStream) { stopCamera(); return; }
    const status = document.getElementById('ptScanStatus');
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      status.textContent = '当前环境不支持实时视频流（本地 file:// 常见），请点击右侧“拍照 / 选图识别二维码”或粘贴结果码。';
      return;
    }
    try {
      scanStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
      const video = document.getElementById('ptScanVideo');
      video.srcObject = scanStream;
      await video.play();
      document.getElementById('ptVideoWrap').style.display = 'block';
      document.getElementById('ptCamBtn').textContent = '⏹ 停止摄像头';
      status.textContent = '摄像头已开启，请对准客户手机屏幕上的结果二维码...';
      scanLoop();
    } catch (e) {
      status.textContent = '无法开启实时摄像头（' + e.message + '），请改用“拍照 / 选图识别二维码”或粘贴结果码。';
    }
  }

  function scanLoop() {
    if (!scanStream) return;
    const video = document.getElementById('ptScanVideo');
    if (video.readyState === video.HAVE_ENOUGH_DATA) {
      const canvas = document.getElementById('ptScanCanvas');
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      const ctx = canvas.getContext('2d', { willReadFrequently: true });
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height);
      const res = jsQR(imgData.data, imgData.width, imgData.height, { inversionAttempts: 'dontInvert' });
      if (res && res.data) {
        stopCamera();
        processScannedPayload(res.data);
        return;
      }
    }
    scanRaf = requestAnimationFrame(scanLoop);
  }

  function decodeQrImage(input) {
    const file = input.files && input.files[0];
    if (!file) return;
    const status = document.getElementById('ptScanStatus');
    status.textContent = '正在识别图片中的二维码...';
    const reader = new FileReader();
    reader.onload = function() {
      const img = new Image();
      img.onload = function() {
        const maxSide = 1400;
        let w = img.width, h = img.height;
        if (Math.max(w, h) > maxSide) {
          const r = maxSide / Math.max(w, h);
          w = Math.round(w * r); h = Math.round(h * r);
        }
        const canvas = document.getElementById('ptScanCanvas');
        canvas.width = w; canvas.height = h;
        const ctx = canvas.getContext('2d', { willReadFrequently: true });
        ctx.drawImage(img, 0, 0, w, h);
        const imgData = ctx.getImageData(0, 0, w, h);
        const res = jsQR(imgData.data, imgData.width, imgData.height, { inversionAttempts: 'attemptBoth' });
        if (res && res.data) {
          processScannedPayload(res.data);
        } else {
          status.textContent = '未在图片中识别到二维码，请确保二维码清晰完整，或让客户点击“复制结果码”发来粘贴。';
        }
      };
      img.src = reader.result;
    };
    reader.readAsDataURL(file);
    input.value = '';
  }

  function importTextCode() {
    const txt = (document.getElementById('ptPasteCode').value || '').trim();
    if (!txt) { alert('请先粘贴结果码文本'); return; }
    processScannedPayload(txt);
  }

  function processScannedPayload(raw) {
    const str = (raw || '').trim();
    try {
      if (str.startsWith('TML1:')) {
        const rec = decodeLiteCode(str);
        const list = getLocalRecords();
        list.push(rec);
        localStorage.setItem(STORAGE_KEY, JSON.stringify(list));
        closeScanner();
        updatePortalCounts();
        if (confirm(`✅ 已成功接收【精简版】快筛记录！\n家长：${rec.parentName || '未填'}（${rec.grade}）\n综合均分：${rec.overall}/10\n\n是否立即进入精简版后台查看？`)) {
          openLite('admin', true);
        } else if (document.getElementById('adminApp').style.display === 'block') {
          refreshAdminData();
        }
      } else if (str.startsWith('TMF1:')) {
        const arc = decodeFullCode(str);
        const arcs = getArchives();
        arcs.push(arc);
        saveArchives(arcs);
        closeScanner();
        updatePortalCounts();
        const srN = countAnswers(arc, 'SR'), erN = countAnswers(arc, 'ER');
        if (confirm(`✅ 已成功接收【完整版】评估档案！\n孩子：${arc.name}（${arc.age}岁 · ${arc.gender}）\n已收答卷：SR ${srN} 题${erN ? ' + ER ' + erN + ' 题' : '（未填 ER）'}\n\n是否立即查看该孩子档案与评估报告？`)) {
          hideAllRoots();
          document.getElementById('fullRoot').style.display = 'block';
          viewArchive(arc.id);
        } else if (document.getElementById('fullRoot').style.display === 'block') {
          renderDashboard();
        }
      } else {
        alert('无法识别该二维码内容：请确认扫描的是本系统生成的精简版（TML1）或完整版（TMF1）结果二维码。');
      }
    } catch (e) {
      alert('解码失败：' + e.message);
    }
  }

  // ---- URL Router on Boot ----
  async function boot() {
    const warn = document.getElementById('ptJsWarn');
    if (warn) warn.style.display = 'none';
    const params = new URLSearchParams(window.location.search);
    const mode = params.get('mode');
    const fill = params.get('fill');
    const uParam = params.get('u');

    const isCloud = window.Cloud ? await window.Cloud.detect() : false;
    if (isCloud && uParam) window.Cloud.setOwnerParam(uParam);

    // Public customer QR fill mode (no login required)
    if (mode === 'lite' && fill === '1') {
      window.PORTAL_FILL_MODE = 'lite';
      document.body.classList.add('fill-mode');
      openLite('audience');
      return;
    }
    if (mode === 'full' && fill === '1') {
      window.PORTAL_FILL_MODE = 'full';
      document.body.classList.add('fill-mode');
      hideAllRoots();
      FullGuest.start('qr');
      return;
    }

    // Cloud mode requires staff/admin login
    if (isCloud) {
      const me = await window.Cloud.fetchMe();
      if (!me) {
        window.Cloud.showLoginScreen();
        return;
      }
      await window.Cloud.syncAll();
      window.Cloud.renderUserBar();
    }

    if (mode === 'lite') {
      openLite(window.location.hash === '#admin' ? 'admin' : 'audience');
    } else if (mode === 'full') {
      openFull('dashboard');
    } else {
      showHome();
    }
  }

  return {
    FULL_ADMIN_PWD,
    makeQrDataUrl,
    encodeLiteRecord,
    decodeLiteCode,
    encodeFullGuest,
    decodeFullCode,
    renderLiteResultQr,
    copyCodeText,
    showHome,
    openLite,
    openFull,
    requestAdminAuth,
    confirmAdminAuth,
    openScreensaverModal,
    drawPoster,
    downloadPoster,
    openSingleQrModal,
    drawSingleQr,
    downloadSingleQr,
    copySingleQrLink,
    openScanner,
    closeScanner,
    closeModal,
    toggleCamera,
    decodeQrImage,
    importTextCode,
    processScannedPayload,
    updatePortalCounts,
    boot
  };
})();

/* =========================================================
   FULL VERSION GUEST WIZARD (SR -> OPTIONAL ER -> SUBMIT)
   ========================================================= */
window.FullGuest = (function() {
  let mode = 'local'; // 'local' (iPad direct save) | 'qr' (mobile scan -> result QR)
  let step = 'info';  // 'info' | 'SR' | 'bridge' | 'ER' | 'done'
  let dimIdx = 0;
  let data = null;

  function freshData() {
    return {
      name: '', age: 6, gender: '男', complaint: '',
      history: emptyHistory(),
      srAnswers: {},
      erAnswers: {}
    };
  }

  function start(m) {
    mode = m || 'local';
    step = 'info';
    dimIdx = 0;
    data = freshData();
    ['portalRoot', 'liteRoot', 'fullRoot'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.style.display = 'none';
    });
    document.getElementById('fullGuestRoot').style.display = 'block';
    document.getElementById('fgNavTitle').textContent = 'SR + ER 深度评估';
    document.getElementById('fgNavRight').innerHTML = mode === 'local'
      ? '<button class="pt-mini-back" onclick="Portal.showHome()">← 主页</button>'
      : '';
    render();
  }

  function exitToAdmin() {
    const pwd = prompt('请输入密码（2026）：');
    if (pwd === Portal.FULL_ADMIN_PWD) {
      document.getElementById('fullGuestRoot').style.display = 'none';
      Portal.openFull('dashboard');
    } else if (pwd !== null) {
      alert('密码不正确');
    }
  }

  function render() {
    const el = document.getElementById('fgView');
    if (step === 'info') renderInfo(el);
    else if (step === 'SR' || step === 'ER') renderQuiz(el, step);
    else if (step === 'bridge') renderBridge(el);
    else if (step === 'done') renderDone(el);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  function renderInfo(el) {
    const h = data.history, n = h.neuro, tv = h.tinnitusVertigo, e = h.ear;
    const ck = v => v ? 'checked' : '';
    el.innerHTML = `<div class="fg-card">
      <h2>基本信息</h2>
      <div class="pt-field"><label>孩子姓名 *</label><input id="fg_n" value="${data.name}" placeholder="姓名或昵称"></div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
        <div class="pt-field"><label>年龄（岁） *</label><input id="fg_a" type="number" min="1" max="18" value="${data.age}"></div>
        <div class="pt-field"><label>性别</label><select id="fg_g"><option ${data.gender==='男'?'selected':''}>男</option><option ${data.gender==='女'?'selected':''}>女</option></select></div>
      </div>
      <div class="pt-field"><label>主诉问题</label><textarea id="fg_c" rows="2" placeholder="希望改善的表现（选填）">${data.complaint}</textarea></div>
      <div class="pt-field"><label>神经系统病史</label>
        <div style="display:flex;flex-wrap:wrap;gap:12px;font-size:13px;padding:4px 0;">
          <label style="font-weight:400;"><input type="checkbox" id="fg_ep" ${ck(n.epilepsy)}> 癫痫</label>
          <label style="font-weight:400;"><input type="checkbox" id="fg_enc" ${ck(n.encephalopathy)}> 脑病/脑发育异常</label>
          <label style="font-weight:400;"><input type="checkbox" id="fg_cp" ${ck(n.cerebralPalsy)}> 脑瘫</label>
          <label style="font-weight:400;"><input type="checkbox" id="fg_st" ${ck(n.stroke)}> 中风/脑外伤</label>
          <label style="font-weight:400;"><input type="checkbox" id="fg_no" ${ck(n.other)}> 其他</label>
        </div>
        <input id="fg_nd" placeholder="补充说明（选填）" value="${n.desc}" style="margin-top:4px;">
      </div>
      <div class="pt-field"><label>耳鸣 / 眩晕</label>
        <div style="display:flex;flex-wrap:wrap;gap:12px;font-size:13px;padding:4px 0;">
          <label style="font-weight:400;"><input type="checkbox" id="fg_tin" ${ck(tv.tinnitus)}> 耳鸣</label>
          <label style="font-weight:400;"><input type="checkbox" id="fg_ver" ${ck(tv.vertigo)}> 眩晕/头晕</label>
        </div>
        <input id="fg_td" placeholder="补充说明（选填）" value="${tv.desc}" style="margin-top:4px;">
      </div>
      <div class="pt-field"><label>耳部病史</label>
        <div style="display:flex;flex-wrap:wrap;gap:12px;font-size:13px;padding:4px 0;">
          <label style="font-weight:400;"><input type="checkbox" id="fg_om" ${ck(e.otitisMedia)}> 中耳炎</label>
          <label style="font-weight:400;"><input type="checkbox" id="fg_surg" ${ck(e.surgery)}> 耳部手术</label>
          <label style="font-weight:400;"><input type="checkbox" id="fg_hl" ${ck(e.hearingLoss)}> 听力损失</label>
          <label style="font-weight:400;"><input type="checkbox" id="fg_oe" ${ck(e.other)}> 其他</label>
        </div>
        <input id="fg_ed" placeholder="补充说明（选填）" value="${e.desc}" style="margin-top:4px;">
      </div>
      <button class="pt-btn pt-btn-primary pt-btn-block" style="margin-top:10px;padding:13px;" onclick="FullGuest.saveInfoAndStartSR()">下一步：SR 问卷 →</button>
    </div>`;
  }

  function saveInfoAndStartSR() {
    const name = document.getElementById('fg_n').value.trim();
    const age = parseInt(document.getElementById('fg_a').value) || 0;
    if (!name || !age) { alert('请填写孩子姓名和年龄'); return; }
    data.name = name;
    data.age = age;
    data.gender = document.getElementById('fg_g').value;
    data.complaint = document.getElementById('fg_c').value.trim();
    data.history = {
      neuro: {
        epilepsy: document.getElementById('fg_ep').checked,
        encephalopathy: document.getElementById('fg_enc').checked,
        cerebralPalsy: document.getElementById('fg_cp').checked,
        stroke: document.getElementById('fg_st').checked,
        other: document.getElementById('fg_no').checked,
        desc: document.getElementById('fg_nd').value.trim()
      },
      tinnitusVertigo: {
        tinnitus: document.getElementById('fg_tin').checked,
        vertigo: document.getElementById('fg_ver').checked,
        desc: document.getElementById('fg_td').value.trim()
      },
      ear: {
        otitisMedia: document.getElementById('fg_om').checked,
        surgery: document.getElementById('fg_surg').checked,
        hearingLoss: document.getElementById('fg_hl').checked,
        other: document.getElementById('fg_oe').checked,
        desc: document.getElementById('fg_ed').value.trim()
      }
    };
    step = 'SR';
    dimIdx = 0;
    render();
  }

  function renderQuiz(el, code) {
    const dims = getDims(code);
    const dim = dims[dimIdx];
    const ansMap = code === 'SR' ? data.srAnswers : data.erAnswers;
    const totalItems = Q.questionnaires[code].item_count;
    const answeredCount = Object.keys(ansMap).length;
    const pct = Math.round((answeredCount / totalItems) * 100);
    const title = code === 'SR' ? 'SR 感官调节问卷（第一部分）' : 'ER 执行调节问卷（第二部分）';

    const tabsHtml = dims.map((d, i) => {
      const done = d.items.every(it => ansMap[it.id] !== undefined);
      return `<span class="fg-tab ${i===dimIdx?'act':(done?'done':'')}" onclick="FullGuest.jumpDim(${i})">${i+1}. ${d.name}</span>`;
    }).join('');

    const itemsHtml = dim.items.map((it, idx) => {
      const cur = ansMap[it.id];
      let opts = '';
      for (let v = 0; v <= 10; v++) {
        opts += `<div class="fg-opt ${cur===v?'sel':''}" onclick="FullGuest.setAns('${code}','${it.id}',${v},this)">${v}</div>`;
      }
      return `<div class="fg-qitem">
        <div class="fg-qtext">${idx + 1}. ${it.text}</div>
        <div style="display:flex;justify-content:space-between;font-size:11px;color:#9CA3AF;margin-bottom:4px;"><span>0 = 从不/无困扰</span><span>10 = 总是/非常严重</span></div>
        <div class="fg-scale">${opts}</div>
        <span class="fg-na ${cur===-1?'sel':''}" onclick="FullGuest.setAns('${code}','${it.id}',-1,this)">不适用</span>
      </div>`;
    }).join('');

    const isLast = dimIdx === dims.length - 1;
    const nextBtnText = code === 'SR'
      ? (isLast ? '完成 SR 部分 →' : '下一维度 →')
      : (isLast ? '✅ 完成并提交全部问卷' : '下一维度 →');

    el.innerHTML = `<div class="fg-card">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;">
        <h2 style="margin:0;border:none;padding:0;">${title}</h2>
        <span style="font-size:12.5px;color:#185FA5;font-weight:600;">已答 ${answeredCount} / ${totalItems} 题（${pct}%）</span>
      </div>
      <div class="fg-pbar"><div class="fg-pbar-fill" style="width:${pct}%"></div></div>
      <div class="fg-tabs">${tabsHtml}</div>
      <h3 style="font-size:15px;color:#0C447C;margin:8px 0 4px;">${dim.name}（本维共 ${dim.items.length} 题）</h3>
      ${itemsHtml}
      <div style="display:flex;gap:10px;margin-top:18px;justify-content:space-between;flex-wrap:wrap;">
        <button class="pt-btn pt-btn-ghost" onclick="FullGuest.prevDim()">${dimIdx===0 ? (code==='SR'?'← 返回基本信息':'← 返回衔接页') : '← 上一维度'}</button>
        <button class="pt-btn pt-btn-primary" onclick="FullGuest.nextDim()">${nextBtnText}</button>
      </div>
    </div>`;
  }

  function setAns(code, itemId, val, el) {
    const ansMap = code === 'SR' ? data.srAnswers : data.erAnswers;
    ansMap[itemId] = val;
    const parent = el.closest('.fg-qitem');
    parent.querySelectorAll('.fg-opt, .fg-na').forEach(x => x.classList.remove('sel'));
    el.classList.add('sel');
    // Update progress text lightly
    const total = Q.questionnaires[code].item_count;
    const cnt = Object.keys(ansMap).length;
    const pct = Math.round((cnt / total) * 100);
    const fill = document.querySelector('#fgView .fg-pbar-fill');
    if (fill) fill.style.width = pct + '%';
  }

  function jumpDim(i) { dimIdx = i; render(); }

  function prevDim() {
    if (dimIdx > 0) { dimIdx--; render(); }
    else if (step === 'SR') { step = 'info'; render(); }
    else if (step === 'ER') { step = 'bridge'; render(); }
  }

  function nextDim() {
    const dims = getDims(step);
    if (dimIdx < dims.length - 1) {
      dimIdx++;
      render();
    } else if (step === 'SR') {
      step = 'bridge';
      render();
    } else if (step === 'ER') {
      submitAll();
    }
  }

  function renderBridge(el) {
    const srCnt = Object.keys(data.srAnswers).length;
    const srTot = Q.questionnaires.SR.item_count;
    const erCnt = Object.keys(data.erAnswers).length;
    el.innerHTML = `<div class="fg-card" style="text-align:center;padding:28px 22px;">
      <h2 style="border:none;text-align:center;margin-bottom:8px;">SR 问卷已完成</h2>
      <p style="font-size:14px;color:#4B5563;margin-bottom:20px;">已答 <b>${srCnt} / ${srTot}</b> 题</p>
      <div style="display:flex;flex-direction:column;gap:10px;max-width:400px;margin:0 auto;">
        <button class="pt-btn pt-btn-primary" style="padding:14px;font-size:15px;" onclick="FullGuest.startER()">继续填写 ER 问卷（56 题）${erCnt?' · 已填'+erCnt+'题':''}</button>
        <button class="pt-btn pt-btn-teal" style="padding:13px;" onclick="FullGuest.submitAll()">跳过 ER，直接提交</button>
        <button class="pt-btn pt-btn-ghost" onclick="FullGuest.backToSR()">← 返回修改 SR</button>
      </div>
    </div>`;
  }

  function startER() { step = 'ER'; dimIdx = 0; render(); }
  function backToSR() { step = 'SR'; dimIdx = getDims('SR').length - 1; render(); }

  let lastSubmittedCode = '';
  let lastCloudResult = null;
  async function submitAll() {
    const srCnt = Object.keys(data.srAnswers).length;
    const erCnt = Object.keys(data.erAnswers).length;
    if (srCnt + erCnt === 0) { alert('请至少作答部分题目后再提交'); return; }
    const code = Portal.encodeFullGuest(data);
    const arc = Portal.decodeFullCode(code);
    lastSubmittedCode = code;
    lastCloudResult = null;

    if (window.Cloud && window.Cloud.isEnabled()) {
      lastCloudResult = await window.Cloud.submitFullArchive(arc);
    }

    if (mode === 'local') {
      const arcs = getArchives();
      arcs.push(arc);
      saveArchives(arcs);
      Portal.updatePortalCounts();
    }
    step = 'done';
    render();
  }

  function renderDone(el) {
    const srCnt = Object.keys(data.srAnswers).length;
    const erCnt = Object.keys(data.erAnswers).length;
    if (mode === 'qr') {
      if (lastCloudResult && lastCloudResult.ok) {
        el.innerHTML = `<div class="fg-card" style="text-align:center;padding:34px 22px;">
          <div style="font-size:44px;margin-bottom:10px;">✅</div>
          <h2 style="border:none;text-align:center;color:#047857;">已提交成功</h2>
          <p style="font-size:14.5px;color:#4B5563;margin:10px 0 22px;">
            <b>${data.name}</b>（${data.age}岁）· SR ${srCnt} 题${erCnt ? ' + ER ' + erCnt + ' 题' : ''}<br><br>
            数据已自动发送给${lastCloudResult.ownerName ? ' <b>' + lastCloudResult.ownerName + '</b>' : '老师'}，无需其他操作。
          </p>
          <div style="display:flex;flex-direction:column;gap:8px;max-width:340px;margin:0 auto;">
            <button class="pt-btn pt-btn-ghost" onclick="FullGuest.start('qr')">填写下一位</button>
          </div>
        </div>`;
        return;
      }
      const qrUrl = Portal.makeQrDataUrl(lastSubmittedCode, 300, 'L');
      el.innerHTML = `<div class="fg-card" style="text-align:center;">
        <h2 style="border:none;text-align:center;color:#047857;">填写完成</h2>
        <p style="font-size:14px;color:#4B5563;margin:0 0 10px;">
          <b>${data.name}</b>（${data.age}岁）· SR ${srCnt} 题${erCnt ? ' + ER ' + erCnt + ' 题' : ''}
        </p>
        <div class="fg-qr-box">
          <div style="font-size:15px;font-weight:700;color:#0C447C;margin-bottom:8px;">请向老师出示结果二维码</div>
          <img src="${qrUrl}" alt="结果二维码" />
        </div>
        <div style="display:flex;flex-direction:column;gap:8px;max-width:360px;margin:14px auto 0;">
          <button class="pt-btn pt-btn-ghost" onclick="Portal.copyCodeText(this)" data-code="${lastSubmittedCode.replace(/"/g, '&quot;')}">复制结果码</button>
          <button class="pt-btn pt-btn-ghost" onclick="FullGuest.start('qr')">填写下一位</button>
        </div>
      </div>`;
    } else {
      const savedTxt = (lastCloudResult && lastCloudResult.ok) ? '已自动同步至后台' : '已保存至本机';
      el.innerHTML = `<div class="fg-card" style="text-align:center;padding:34px 22px;">
        <div style="font-size:44px;margin-bottom:10px;">✅</div>
        <h2 style="border:none;text-align:center;color:#047857;">${savedTxt}</h2>
        <p style="font-size:14.5px;color:#4B5563;margin:10px 0 22px;">
          <b>${data.name}</b>（${data.age}岁）· SR ${srCnt} 题${erCnt ? ' + ER ' + erCnt + ' 题' : ''}<br><br>
          <b>请将 iPad 交还老师</b>
        </p>
        <div style="display:flex;flex-direction:column;gap:10px;max-width:340px;margin:0 auto;">
          <button class="pt-btn pt-btn-primary" onclick="Portal.showHome()">← 返回主页</button>
          <button class="pt-btn pt-btn-ghost" onclick="FullGuest.start('local')">填写下一位</button>
        </div>
      </div>`;
    }
  }

  return { start, exitToAdmin, saveInfoAndStartSR, setAns, jumpDim, prevDim, nextDim, startER, backToSR, submitAll };
})();

// Boot router once DOM is ready
window.addEventListener('DOMContentLoaded', () => { Portal.boot(); });
"""

# Assemble final single HTML file
final_html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="儿童视听评估">
<title>儿童视听评估系统</title>
<script>/* lib/chart.umd.min.js */
{chart_js}
</script>
<script>/* lib/jszip.min.js */
{jszip_js}
</script>
<script>/* data.js */
{data_js}
</script>
<script>/* qrcode.min.js (MIT) */
{qrcode_js}
</script>
<script>/* jsQR.min.js (Apache-2.0) */
{jsqr_js}
</script>
<style>
{portal_css}
</style>
<style>
/* ---- LITE APP SCOPED CSS ---- */
{lite_css_scoped}
</style>
<style>
/* ---- FULL APP SCOPED CSS ---- */
{full_css_scoped}
</style>
</head>
<body>

{portal_html}

<div id="liteRoot" style="display:none;">
{lite_body}
<div style="padding:16px 12px 24px;text-align:center;font-size:11.5px;color:#64748B;line-height:1.65;">
  仅供教育与听觉倾听功能训练辅助参考，非临床医疗诊断 · Copyright © 2026 深圳市洗耳魔文化传播有限公司版权所有 · <a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener" style="color:#64748B;text-decoration:none;">粤ICP备15028598号-11</a>
</div>
</div>

<div id="fullRoot" style="display:none;">
{full_body}
<div style="padding:16px 12px 24px;text-align:center;font-size:11.5px;color:#64748B;line-height:1.65;">
  仅供教育与听觉倾听功能训练辅助参考，非临床医疗诊断 · Copyright © 2026 深圳市洗耳魔文化传播有限公司版权所有 · <a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener" style="color:#64748B;text-decoration:none;">粤ICP备15028598号-11</a>
</div>
</div>

<script>
/* ---- LITE APP SCRIPT ---- */
{safe_js(lite_script)}
</script>

<script>
/* ---- FULL APP SCRIPT ---- */
{safe_js(full_script)}
</script>

<script>
/* ---- CLOUD MULTI-USER BRIDGE ---- */
{cloud_js}
</script>

<script>
/* ---- PORTAL, CODEC, SCREENSAVER & FULL GUEST WIZARD ---- */
{safe_js(portal_js)}
</script>
</body>
</html>
"""

OUT_PATH.write_text(final_html, encoding='utf-8')
print(f"SUCCESS: Built {OUT_PATH} ({OUT_PATH.stat().st_size:,} bytes)")
