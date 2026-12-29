/* =========================================================
   CLOUD MULTI-USER AUTH, AUTO-SUBMIT & SYNC BRIDGE
   ========================================================= */
window.Cloud = (function() {
  let enabled = false;
  let user = null; // { id, username, display_name, role }
  let ownerParam = null; // URL ?u=<username> for public QR fill
  let lastFullSnapshot = {}; // id -> json string for diff sync
  let suppressFullSync = false;

  async function api(path, opts) {
    const res = await fetch(path, Object.assign({
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' }
    }, opts || {}));
    let data = {};
    try { data = await res.json(); } catch (e) {}
    if (!res.ok) {
      const err = new Error(data.detail || ('请求失败 (' + res.status + ')'));
      err.status = res.status;
      throw err;
    }
    return data;
  }

  async function detect() {
    if (!window.location.protocol.startsWith('http')) {
      enabled = false;
      return false;
    }
    try {
      const res = await fetch('/api/health', { cache: 'no-store' });
      if (!res.ok) return false;
      const d = await res.json();
      enabled = !!(d && d.ok && d.mode === 'cloud');
      if (enabled && document.body) document.body.classList.add('cloud-mode');
      return enabled;
    } catch (e) {
      enabled = false;
      return false;
    }
  }

  function isEnabled() { return enabled; }
  function getUser() { return user; }
  function getOwnerParam() { return ownerParam; }
  function setOwnerParam(u) { ownerParam = u ? String(u).trim() : null; }

  async function fetchMe() {
    try {
      const d = await api('/api/auth/me');
      user = d.user || null;
      return user;
    } catch (e) {
      user = null;
      return null;
    }
  }

  function renderUserBar() {
    const bar = document.getElementById('ptUserBar');
    if (!bar) return;
    if (!enabled || !user) {
      bar.style.display = 'none';
      return;
    }
    bar.style.display = 'flex';
    const roleTag = user.role === 'admin'
      ? '<span style="background:#FEF3C7;color:#92400E;font-size:11px;padding:2px 8px;border-radius:999px;font-weight:700;">管理员</span>'
      : (user.role === 'manager'
        ? '<span style="background:#DBEAFE;color:#1E40AF;font-size:11px;padding:2px 8px;border-radius:999px;font-weight:700;">机构主管</span>'
        : '');
    const adminBtn = user.role === 'admin'
      ? '<button class="pt-mini-back" onclick="Cloud.openUsersModal()">👥 账号管理</button>'
      : (user.role === 'manager'
        ? '<button class="pt-mini-back" onclick="Cloud.openUsersModal()">👥 下级账号管理</button>'
        : '');
    bar.innerHTML = `
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <span style="font-size:13px;font-weight:600;">👤 ${escapeHtml(user.display_name)}</span>
        ${roleTag}
      </div>
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        ${adminBtn}
        <button class="pt-mini-back" onclick="Cloud.openChangePwdModal()">改密码</button>
        <button class="pt-mini-back" onclick="Cloud.logout()">退出</button>
      </div>
    `;
  }

  function escapeHtml(s) {
    return String(s || '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function showLoginScreen() {
    ['portalRoot', 'liteRoot', 'fullRoot', 'fullGuestRoot'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.style.display = 'none';
    });
    const lr = document.getElementById('ptLoginRoot');
    if (lr) lr.style.display = 'flex';
    const err = document.getElementById('ptLoginErr');
    if (err) err.style.display = 'none';
    const inp = document.getElementById('ptLoginUser');
    if (inp) setTimeout(() => inp.focus(), 50);
  }

  function hideLoginScreen() {
    const lr = document.getElementById('ptLoginRoot');
    if (lr) lr.style.display = 'none';
  }

  async function doLogin() {
    const u = (document.getElementById('ptLoginUser').value || '').trim();
    const p = (document.getElementById('ptLoginPwd').value || '').trim();
    const err = document.getElementById('ptLoginErr');
    if (!u || !p) {
      err.textContent = '请输入账号和密码';
      err.style.display = 'block';
      return;
    }
    try {
      err.style.display = 'none';
      const d = await api('/api/auth/login', { method: 'POST', body: JSON.stringify({ username: u, password: p }) });
      user = d.user;
      document.getElementById('ptLoginPwd').value = '';
      hideLoginScreen();
      await syncAll();
      renderUserBar();
      Portal.showHome();
    } catch (e) {
      err.textContent = e.message || '登录失败';
      err.style.display = 'block';
    }
  }

  async function logout() {
    try { await api('/api/auth/logout', { method: 'POST' }); } catch (e) {}
    user = null;
    suppressFullSync = true;
    try {
      localStorage.removeItem('tomatis_campus_screening_records_v1');
      localStorage.removeItem('tomatis_proto');
    } catch (e) {}
    lastFullSnapshot = {};
    suppressFullSync = false;
    renderUserBar();
    showLoginScreen();
  }

  async function verifyCurrentPassword(pwd) {
    await api('/api/auth/verify', { method: 'POST', body: JSON.stringify({ password: pwd }) });
    return true;
  }

  // ---- Change Own Password ----
  function openChangePwdModal() {
    document.getElementById('ptOldPwd').value = '';
    document.getElementById('ptNewPwd').value = '';
    document.getElementById('ptNewPwd2').value = '';
    document.getElementById('ptChangePwdErr').style.display = 'none';
    document.getElementById('ptChangePwdModal').classList.add('open');
  }

  async function submitChangePwd() {
    const old_password = document.getElementById('ptOldPwd').value;
    const new_password = document.getElementById('ptNewPwd').value;
    const new2 = document.getElementById('ptNewPwd2').value;
    const err = document.getElementById('ptChangePwdErr');
    if (!old_password || new_password.length < 4) {
      err.textContent = '请填写原密码，新密码至少 4 位';
      err.style.display = 'block';
      return;
    }
    if (new_password !== new2) {
      err.textContent = '两次输入的新密码不一致';
      err.style.display = 'block';
      return;
    }
    try {
      await api('/api/auth/change-password', { method: 'POST', body: JSON.stringify({ old_password, new_password }) });
      Portal.closeModal('ptChangePwdModal');
      alert('密码修改成功');
    } catch (e) {
      err.textContent = e.message;
      err.style.display = 'block';
    }
  }

  // ---- Admin & Manager Users Management ----
  function openUsersModal() {
    if (!user || (user.role !== 'admin' && user.role !== 'manager')) return;
    const isAdmin = user.role === 'admin';
    const titleEl = document.getElementById('ptUsersModalTitle');
    if (titleEl) titleEl.textContent = isAdmin ? '👥 账号管理' : '👥 下级账号管理';
    const formTitle = document.getElementById('ptNewUserFormTitle');
    if (formTitle) formTitle.textContent = isAdmin ? '新增账号' : '新增下级账号';
    const roleSel = document.getElementById('ptNewURole');
    const parentSel = document.getElementById('ptNewUParent');
    if (roleSel) {
      roleSel.style.display = isAdmin ? '' : 'none';
      roleSel.value = 'staff';
    }
    if (parentSel) parentSel.style.display = isAdmin ? '' : 'none';
    document.getElementById('ptUsersModal').classList.add('open');
    loadUsersList();
  }

  function onNewRoleChange() {
    const roleSel = document.getElementById('ptNewURole');
    const parentSel = document.getElementById('ptNewUParent');
    if (!roleSel || !parentSel) return;
    parentSel.style.display = (user && user.role === 'admin' && roleSel.value === 'staff') ? '' : 'none';
  }

  async function loadUsersList() {
    const box = document.getElementById('ptUsersList');
    box.innerHTML = '<div style="text-align:center;padding:16px;color:#6B7280;font-size:13px;">加载中...</div>';
    try {
      const d = await api('/api/admin/users');
      const list = d.users || [];
      const isAdmin = user && user.role === 'admin';
      // Populate parent dropdown for admin
      const parentSel = document.getElementById('ptNewUParent');
      if (isAdmin && parentSel) {
        const managers = list.filter(x => x.role === 'manager');
        parentSel.innerHTML = '<option value="">直属总部（无上级）</option>' +
          managers.map(m => `<option value="${m.id}">归属：${escapeHtml(m.display_name)} (${escapeHtml(m.username)})</option>`).join('');
      }
      if (!list.length) {
        box.innerHTML = `<div style="text-align:center;padding:16px;color:#6B7280;font-size:13px;">${isAdmin ? '暂无账号' : '暂无下级账号，可在上方新增'}</div>`;
        return;
      }
      box.innerHTML = list.map(u => {
        const isSelf = user && u.id === user.id;
        const roleTxt = u.role === 'admin'
          ? '<span style="color:#B45309;font-weight:600;">管理员</span>'
          : (u.role === 'manager'
            ? '<span style="color:#1D4ED8;font-weight:600;">机构主管</span>'
            : (u.parent_name ? `下级账号 · 归属 ${escapeHtml(u.parent_name)}` : '普通账号'));
        const statusTxt = u.is_active ? '<span style="color:#059669;">启用</span>' : '<span style="color:#DC2626;">已禁用</span>';
        return `<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 12px;border:1px solid #E5E7EB;border-radius:10px;margin-bottom:8px;flex-wrap:wrap;">
          <div>
            <div style="font-size:14px;font-weight:700;color:#111827;">${escapeHtml(u.display_name)} <span style="font-weight:400;color:#6B7280;font-size:12px;">(${escapeHtml(u.username)})</span></div>
            <div style="font-size:12px;color:#6B7280;margin-top:2px;">${roleTxt} · ${statusTxt} · 快筛 ${u.lite_count} 份 / 深度 ${u.full_count} 份</div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button class="pt-btn pt-btn-ghost" style="padding:5px 10px;font-size:12px;" onclick="Cloud.renameUser(${u.id}, '${escapeHtml(u.display_name)}')">改名</button>
            <button class="pt-btn pt-btn-ghost" style="padding:5px 10px;font-size:12px;" onclick="Cloud.resetUserPwd(${u.id}, '${escapeHtml(u.display_name)}')">重置密码</button>
            ${!isSelf ? `<button class="pt-btn pt-btn-ghost" style="padding:5px 10px;font-size:12px;" onclick="Cloud.toggleUserActive(${u.id}, ${u.is_active ? 'false' : 'true'})">${u.is_active ? '禁用' : '启用'}</button>` : ''}
            ${!isSelf && (u.lite_count + u.full_count === 0) ? `<button class="pt-btn pt-btn-danger" style="padding:5px 10px;font-size:12px;" onclick="Cloud.deleteUser(${u.id}, '${escapeHtml(u.display_name)}')">删除</button>` : ''}
          </div>
        </div>`;
      }).join('');
    } catch (e) {
      box.innerHTML = `<div style="color:#DC2626;font-size:13px;padding:10px;">加载失败：${escapeHtml(e.message)}</div>`;
    }
  }

  async function createUser() {
    const username = (document.getElementById('ptNewUName').value || '').trim();
    const display_name = (document.getElementById('ptNewDName').value || '').trim();
    const password = (document.getElementById('ptNewUPwd').value || '').trim();
    const isAdmin = user && user.role === 'admin';
    const role = isAdmin ? (document.getElementById('ptNewURole').value || 'staff') : 'staff';
    const pVal = isAdmin && role === 'staff' ? (document.getElementById('ptNewUParent')?.value || '') : '';
    const parent_id = pVal ? Number(pVal) : null;
    if (!username || !display_name || password.length < 4) {
      alert('请填写登录名、姓名，密码至少 4 位');
      return;
    }
    try {
      await api('/api/admin/users', { method: 'POST', body: JSON.stringify({ username, display_name, password, role, parent_id }) });
      document.getElementById('ptNewUName').value = '';
      document.getElementById('ptNewDName').value = '';
      document.getElementById('ptNewUPwd').value = '';
      await loadUsersList();
    } catch (e) {
      alert(e.message);
    }
  }

  async function renameUser(uid, oldName) {
    const name = prompt(`修改「${oldName}」的显示名称：`, oldName);
    if (!name || !name.trim() || name.trim() === oldName) return;
    try {
      await api('/api/admin/users/' + uid, { method: 'PATCH', body: JSON.stringify({ display_name: name.trim() }) });
      await loadUsersList();
      if (user && user.id === uid) {
        user.display_name = name.trim();
        renderUserBar();
      }
    } catch (e) { alert(e.message); }
  }

  async function resetUserPwd(uid, dname) {
    const pwd = prompt(`为「${dname}」设置新密码（至少 4 位）：`);
    if (!pwd) return;
    if (pwd.length < 4) { alert('密码至少 4 位'); return; }
    try {
      await api('/api/admin/users/' + uid, { method: 'PATCH', body: JSON.stringify({ password: pwd }) });
      alert('密码已重置');
    } catch (e) { alert(e.message); }
  }

  async function toggleUserActive(uid, active) {
    try {
      await api('/api/admin/users/' + uid, { method: 'PATCH', body: JSON.stringify({ is_active: active }) });
      await loadUsersList();
    } catch (e) { alert(e.message); }
  }

  async function deleteUser(uid, dname) {
    if (!confirm(`确认删除账号「${dname}」？`)) return;
    try {
      await api('/api/admin/users/' + uid, { method: 'DELETE' });
      await loadUsersList();
    } catch (e) { alert(e.message); }
  }

  // ---- Data Sync (Lite & Full) ----
  async function syncLite() {
    if (!enabled || !user) return;
    try {
      const d = await api('/api/lite/records');
      const list = Array.isArray(d.records) ? d.records : [];
      try { localStorage.setItem('tomatis_campus_screening_records_v1', JSON.stringify(list)); } catch (e) {}
      Portal.updatePortalCounts();
      return list;
    } catch (e) {
      console.warn('syncLite failed:', e);
    }
  }

  async function syncFull() {
    if (!enabled || !user) return;
    try {
      const d = await api('/api/full/archives');
      const list = Array.isArray(d.archives) ? d.archives : [];
      suppressFullSync = true;
      lastFullSnapshot = {};
      list.forEach(a => { if (a && a.id) lastFullSnapshot[a.id] = JSON.stringify(a); });
      if (typeof saveArchives === 'function') {
        saveArchives(list);
      } else {
        try { localStorage.setItem('tomatis_proto', JSON.stringify(list)); } catch (e) {}
      }
      suppressFullSync = false;
      Portal.updatePortalCounts();
      return list;
    } catch (e) {
      suppressFullSync = false;
      console.warn('syncFull failed:', e);
    }
  }

  async function syncAll() {
    await Promise.all([syncLite(), syncFull()]);
  }

  async function submitLiteRecord(rec) {
    if (!enabled) return { cloud: false };
    try {
      if (window.PORTAL_FILL_MODE === 'lite' && ownerParam) {
        const d = await api('/api/public/lite/' + encodeURIComponent(ownerParam), {
          method: 'POST',
          body: JSON.stringify(rec)
        });
        return { cloud: true, ok: true, ownerName: d.owner_name || ownerParam };
      }
      if (user) {
        await api('/api/lite/records', { method: 'POST', body: JSON.stringify(rec) });
        return { cloud: true, ok: true, ownerName: user.display_name };
      }
      return { cloud: false };
    } catch (e) {
      return { cloud: true, ok: false, error: e.message };
    }
  }

  async function submitFullArchive(arc) {
    if (!enabled) return { cloud: false };
    try {
      if (window.PORTAL_FILL_MODE === 'full' && ownerParam) {
        const d = await api('/api/public/full/' + encodeURIComponent(ownerParam), {
          method: 'POST',
          body: JSON.stringify(arc)
        });
        return { cloud: true, ok: true, ownerName: d.owner_name || ownerParam };
      }
      if (user) {
        await api('/api/full/archives', { method: 'POST', body: JSON.stringify(arc) });
        lastFullSnapshot[arc.id] = JSON.stringify(arc);
        return { cloud: true, ok: true, ownerName: user.display_name };
      }
      return { cloud: false };
    } catch (e) {
      return { cloud: true, ok: false, error: e.message };
    }
  }

  function onFullArchivesSaved(list) {
    if (!enabled || !user || suppressFullSync || !Array.isArray(list)) return;
    const nextMap = {};
    list.forEach(a => { if (a && a.id) nextMap[a.id] = JSON.stringify(a); });
    // Upsert new or modified
    list.forEach(a => {
      if (!a || !a.id) return;
      if (lastFullSnapshot[a.id] !== nextMap[a.id]) {
        api('/api/full/archives', { method: 'POST', body: JSON.stringify(a) }).catch(err => console.warn('push full failed:', err));
      }
    });
    // Delete removed
    Object.keys(lastFullSnapshot).forEach(oldId => {
      if (!(oldId in nextMap)) {
        api('/api/full/archives/' + encodeURIComponent(oldId), { method: 'DELETE' }).catch(err => console.warn('del full failed:', err));
      }
    });
    lastFullSnapshot = nextMap;
  }

  async function refreshLiteAdmin() {
    if (enabled && user) {
      await syncLite();
    }
    if (typeof refreshAdminData === 'function') refreshAdminData();
  }

  async function saveLiteRecord(rec) {
    if (!enabled || !user || !rec) return;
    try {
      await api('/api/lite/records', { method: 'POST', body: JSON.stringify(rec) });
    } catch (e) { console.warn('saveLiteRecord failed:', e); }
  }

  async function deleteLiteRecord(rid) {
    if (!enabled || !user) return;
    try {
      await api('/api/lite/records/' + encodeURIComponent(rid), { method: 'DELETE' });
    } catch (e) { console.warn('deleteLiteRecord failed:', e); }
  }

  async function refreshFullAdmin() {
    if (enabled && user) {
      await syncFull();
    }
    if (typeof renderDashboard === 'function') renderDashboard();
  }

  return {
    detect,
    isEnabled,
    getUser,
    getOwnerParam,
    setOwnerParam,
    fetchMe,
    renderUserBar,
    showLoginScreen,
    hideLoginScreen,
    doLogin,
    logout,
    verifyCurrentPassword,
    openChangePwdModal,
    submitChangePwd,
    openUsersModal,
    onNewRoleChange,
    loadUsersList,
    createUser,
    renameUser,
    resetUserPwd,
    toggleUserActive,
    deleteUser,
    syncLite,
    syncFull,
    syncAll,
    submitLiteRecord,
    submitFullArchive,
    onFullArchivesSaved,
    saveLiteRecord,
    deleteLiteRecord,
    refreshLiteAdmin,
    refreshFullAdmin
  };
})();
