"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const app = $("#app");
const dialog = $("#dialog");
const state = { user: null, token: localStorage.getItem("token"), settings: {} };

const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const day = (iso) =>
  /* times are the library's wall clock; show them as sent */
  iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
const money = (n) => "₹" + n;
const isStaff = () => state.user && state.user.role === "librarian";

async function api(path, { method = "GET", body, params } = {}) {
  const url = new URL(path, location.origin);
  for (const [k, v] of Object.entries(params || {})) if (v !== "" && v != null && v !== false) url.searchParams.set(k, v);
  const headers = {};
  if (state.token) headers.Authorization = "Bearer " + state.token;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (res.status === 401 && state.user) {
    signOut();
    throw new Error("Your session has expired. Sign in again.");
  }
  if (res.status === 204) return null;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    let msg = data && data.detail;
    if (Array.isArray(msg)) msg = msg.map((e) => `${e.loc[e.loc.length - 1]}: ${e.msg}`).join("; ");
    throw new Error(msg || `Request failed (${res.status})`);
  }
  return data;
}

dialog.addEventListener("close", () => (dialog.innerHTML = ""));

let toastTimer;
function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "show" + (bad ? " bad" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = ""), bad ? 5000 : 2500);
}

/* Run an action from a button; report failures, then refresh the current view. */
async function act(fn, done) {
  try {
    await fn();
    if (done) toast(done);
    await render();
  } catch (e) {
    toast(e.message, true);
  }
}

function signOut() {
  localStorage.removeItem("token");
  state.token = null;
  state.user = null;
  if (dialog.open) dialog.close();
  render();
}

/* ---------- dialogs ---------- */

function openForm(title, fieldsHtml, onSubmit, submitLabel = "Save") {
  dialog.innerHTML = `<form method="dialog"><h2>${esc(title)}</h2>${fieldsHtml}
    <div class="error"></div>
    <div class="buttons"><button type="button" data-cancel>Cancel</button>
    <button class="primary" type="submit">${esc(submitLabel)}</button></div></form>`;
  const form = $("form", dialog);
  $("[data-cancel]", form).onclick = () => dialog.close();
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const btn = $("button[type=submit]", form);
    btn.disabled = true;
    try {
      await onSubmit(Object.fromEntries(new FormData(form)), form);
      dialog.close();
      await render();
    } catch (e) {
      $(".error", form).textContent = e.message;
    } finally {
      btn.disabled = false;
    }
  };
  dialog.showModal();
  return form;
}

const field = (label, name, value = "", attrs = "") =>
  `<div class="field"><label for="f-${name}">${esc(label)}</label>
   <input id="f-${name}" name="${name}" value="${esc(value)}" ${attrs}></div>`;

function bookForm(book) {
  const b = book || { total_copies: 1 };
  openForm(
    book ? "Edit book" : "Add book",
    field("Title", "title", b.title, "required maxlength=255") +
      field("Author", "author", b.author, "required maxlength=255") +
      `<div class="row">${field("ISBN", "isbn", b.isbn, "maxlength=20")}${field("Category", "category", b.category, "maxlength=80")}</div>
       <div class="row">${field("Publisher", "publisher", b.publisher, "maxlength=160")}${field("Year", "year", b.year, 'type="number" min=0 max=2100')}</div>
       <div class="row">${field("Shelf", "shelf", b.shelf, "maxlength=40")}${field("Copies", "total_copies", b.total_copies, 'type="number" min=0 required')}</div>
       <div class="field"><label for="f-description">Description</label>
       <textarea id="f-description" name="description" rows="3">${esc(b.description)}</textarea></div>`,
    async (d) => {
      const body = { ...d, isbn: d.isbn || null, year: d.year === "" ? null : Number(d.year), total_copies: Number(d.total_copies) };
      await api(book ? `/api/books/${book.id}` : "/api/books", { method: book ? "PUT" : "POST", body });
      toast(book ? "Book updated" : "Book added");
    }
  );
}

function memberForm(m) {
  openForm(
    m ? "Edit member" : "Add member",
    field("Name", "name", m && m.name, "required maxlength=120") +
      `<div class="row">${field("Email", "email", m && m.email, 'type="email" required')}${field("Phone", "phone", m && m.phone, "maxlength=30")}</div>
       <div class="row">${field(m ? "New password (optional)" : "Password", "password", "", `type="password" minlength=8 maxlength=72 autocomplete="new-password" ${m ? "" : "required"}`)}
       <div class="field"><label for="f-role">Role</label><select id="f-role" name="role">
         <option value="member">Member</option>
         <option value="librarian" ${m && m.role === "librarian" ? "selected" : ""}>Librarian</option></select></div></div>`,
    async (d) => {
      if (!d.password) delete d.password;
      await api(m ? `/api/members/${m.id}` : "/api/members", { method: m ? "PUT" : "POST", body: d });
      toast(m ? "Member updated" : "Member added");
    }
  );
}

async function pickMemberForm(title, label, book, submit) {
  const options = async (q) =>
    (await api("/api/members", { params: { q, active: "true", limit: 50 } }))
      .map((m) => `<option value="${m.id}">${esc(m.name)} — ${esc(m.email)} (${m.active_loans} on loan${m.unpaid_fines ? ", owes " + money(m.unpaid_fines) : ""})</option>`)
      .join("");
  const form = openForm(
    title,
    `<p><strong>${esc(book.title)}</strong> <span class="sub">by ${esc(book.author)}</span></p>
     <div class="field"><label for="f-find">Find member</label><input id="f-find" type="search" placeholder="Name or email" autocomplete="off"></div>
     <div class="field"><label for="f-user">Member</label><select id="f-user" name="user_id" size="6" required>${await options("")}</select></div>`,
    (d) => submit(Number(d.user_id)),
    label
  );
  let timer;
  $("#f-find", form).oninput = (ev) => {
    clearTimeout(timer);
    const q = ev.target.value;
    timer = setTimeout(async () => {
      const html = await options(q).catch(() => "");
      if ($("#f-find", form).value === q) $("#f-user", form).innerHTML = html;
    }, 200);
  };
}

const issueForm = (book) =>
  pickMemberForm(`Issue book`, "Issue", book, async (user_id) => {
    const loan = await api("/api/loans", { method: "POST", body: { book_id: book.id, user_id } });
    toast(`Issued. Due ${day(loan.due_at)}`);
  });

const reserveForForm = (book) =>
  pickMemberForm("Reserve for a member", "Reserve", book, async (user_id) => {
    await api("/api/reservations", { method: "POST", body: { book_id: book.id, user_id } });
    toast("Reserved");
  });

function passwordForm() {
  openForm(
    "Change password",
    field("Current password", "current_password", "", 'type="password" required autocomplete="current-password"') +
      field("New password (8+ characters)", "new_password", "", 'type="password" required minlength=8 maxlength=72 autocomplete="new-password"'),
    async (d) => {
      const data = await api("/api/auth/change-password", { method: "POST", body: d });
      state.token = data.access_token;
      localStorage.setItem("token", state.token);
      toast("Password changed");
    }
  );
}

/* ---------- views ---------- */

const views = {};
const view = { books: { q: "", category: "", available: false, page: 1 }, loans: { status: "open", q: "", page: 1 }, members: { q: "" } };

function table(head, rows, emptyText) {
  if (!rows.length) return `<div class="card empty">${esc(emptyText)}</div>`;
  return `<div class="card table-wrap"><table><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>
    <tbody>${rows.join("")}</tbody></table></div>`;
}

function pager(total, page, size) {
  const pages = Math.max(1, Math.ceil(total / size));
  if (pages <= 1) return "";
  return `<div class="pager"><span>Page ${page} of ${pages} · ${total} total</span>
    <button class="small" data-page="${page - 1}" ${page <= 1 ? "disabled" : ""}>Previous</button>
    <button class="small" data-page="${page + 1}" ${page >= pages ? "disabled" : ""}>Next</button></div>`;
}

/* After a delete or return the current page can be past the end; step back to the last one. */
function clampPage(f, total, size) {
  const last = Math.max(1, Math.ceil(total / size));
  if (f.page <= last) return false;
  f.page = last;
  return true;
}

function loanBadge(l) {
  if (l.status === "overdue") return `<span class="badge bad">${l.days_overdue} day${l.days_overdue === 1 ? "" : "s"} overdue</span>`;
  if (l.status === "active") return `<span class="badge info">On loan</span>`;
  if (l.fine && !l.fine_paid) return `<span class="badge warn">Fine due ${money(l.fine)}</span>`;
  return `<span class="badge mute">Returned</span>`;
}

views.dashboard = async (root) => {
  const s = await api("/api/stats");
  const card = (n, l, alert) => `<div class="card stat ${alert && n ? "alert" : ""}"><div class="n">${esc(n)}</div><div class="l">${l}</div></div>`;
  root.innerHTML = `<div class="bar"><h1>Dashboard</h1></div>
    <div class="stats">${card(s.titles, "Titles")}${card(s.copies, "Copies")}${card(s.members, "Active members")}
      ${card(s.open_loans, "Books on loan")}${card(s.overdue_loans, "Overdue", true)}
      ${card(s.active_reservations, "Reservations")}${card(money(s.unpaid_fines), "Unpaid fines", s.unpaid_fines > 0)}</div>
    <div class="cols"><div><h2>Overdue books</h2>${table(
      ["Book", "Member", "Due", ""],
      s.overdue.map((l) => `<tr><td>${esc(l.book_title)}</td><td>${esc(l.user_name)}<div class="sub">${esc(l.user_email)}</div></td>
        <td>${day(l.due_at)}<div class="sub">${l.days_overdue} days · ${money(l.fine)}</div></td>
        <td class="actions"><button class="small" data-return="${l.id}">Return</button></td></tr>`),
      "Nothing is overdue."
    )}</div><div><h2>Most borrowed</h2>${table(
      ["Book", "Loans"],
      s.top_books.map((b) => `<tr><td>${esc(b.title)}<div class="sub">${esc(b.author)}</div></td><td>${b.loans}</td></tr>`),
      "No loans yet."
    )}</div></div>`;
  root.onclick = (ev) => {
    const id = ev.target.dataset.return;
    if (id) act(() => returnLoan(id));
  };
};

async function returnLoan(id) {
  const l = await api(`/api/loans/${id}/return`, { method: "POST" });
  toast(l.fine ? `Returned. Fine due: ${money(l.fine)}` : "Returned");
}

views.books = async (root) => {
  const f = view.books;
  const size = 20;
  const load = () => api("/api/books", { params: { q: f.q, category: f.category, available: f.available, page: f.page, page_size: size } });
  let [data, cats] = await Promise.all([load(), api("/api/categories")]);
  if (clampPage(f, data.total, size)) data = await load();
  const byId = new Map(data.items.map((b) => [b.id, b]));
  const rows = data.items.map((b) => {
    const free = b.available_copies - b.reservations > 0;
    const badge = b.total_copies === 0
      ? `<span class="badge mute">Withdrawn</span>`
      : b.available_copies > 0
        ? free
          ? `<span class="badge ok">${b.available_copies - b.reservations} of ${b.total_copies} available</span>`
          : `<span class="badge warn">Held for reservation</span>`
        : `<span class="badge bad">All ${b.total_copies} on loan</span>`;
    const queue = b.reservations ? `<div class="sub">${b.reservations} reserved</div>` : "";
    let actions;
    if (isStaff()) {
      actions = `${b.available_copies > 0 ? `<button class="small primary" data-do="issue" data-id="${b.id}">Issue</button>` : ""}
        ${!free && b.total_copies > 0 ? `<button class="small" data-do="reserveFor" data-id="${b.id}">Reserve</button>` : ""}
        <button class="small" data-do="edit" data-id="${b.id}">Edit</button>
        <button class="small danger" data-do="delete" data-id="${b.id}">Delete</button>`;
    } else {
      actions = !free && b.total_copies > 0 ? `<button class="small" data-do="reserve" data-id="${b.id}">Reserve</button>` : "";
    }
    return `<tr><td><strong>${esc(b.title)}</strong><div class="sub">${esc(b.author)}${b.year ? " · " + b.year : ""}${b.isbn ? " · ISBN " + esc(b.isbn) : ""}</div></td>
      <td>${esc(b.category)}</td><td>${esc(b.shelf)}</td><td>${badge}${queue}</td><td class="actions">${actions}</td></tr>`;
  });
  root.innerHTML = `<div class="bar"><h1>Catalog</h1>
      <input type="search" id="q" placeholder="Search title, author or ISBN" value="${esc(f.q)}" aria-label="Search books">
      <select id="cat" aria-label="Category"><option value="">All categories</option>${cats.map((c) => `<option ${c === f.category ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>
      <label><input type="checkbox" id="avail" ${f.available ? "checked" : ""}> Available only</label>
      ${isStaff() ? `<button class="primary" id="add">Add book</button>` : ""}</div>
    ${table(["Book", "Category", "Shelf", "Availability", ""], rows, f.q || f.category || f.available ? "No books match." : "The catalog is empty.")}
    ${pager(data.total, f.page, size)}`;
  bindSearch(root, "#q", (v) => Object.assign(f, { q: v, page: 1 }));
  $("#cat", root).onchange = (ev) => { Object.assign(f, { category: ev.target.value, page: 1 }); render(); };
  $("#avail", root).onchange = (ev) => { Object.assign(f, { available: ev.target.checked, page: 1 }); render(); };
  if ($("#add", root)) $("#add", root).onclick = () => bookForm();
  root.onclick = (ev) => {
    const d = ev.target.dataset;
    if (d.page) { f.page = Number(d.page); return render(); }
    const b = byId.get(Number(d.id));
    if (!b) return;
    if (d.do === "issue") issueForm(b).catch((e) => toast(e.message, true));
    if (d.do === "reserveFor") reserveForForm(b).catch((e) => toast(e.message, true));
    if (d.do === "edit") bookForm(b);
    if (d.do === "reserve") act(() => api("/api/reservations", { method: "POST", body: { book_id: b.id } }), "Reserved. See Reservations for your place in the queue.");
    if (d.do === "delete" && confirm(`Delete “${b.title}”?`)) act(() => api(`/api/books/${b.id}`, { method: "DELETE" }), "Book deleted");
  };
};

/* Re-render on typing, keeping focus and caret in the search box. */
function bindSearch(root, sel, apply) {
  let timer;
  $(sel, root).oninput = (ev) => {
    clearTimeout(timer);
    const value = ev.target.value;
    timer = setTimeout(async () => {
      apply(value);
      await render();
      const box = $(sel);
      if (box) { box.focus(); box.setSelectionRange(box.value.length, box.value.length); }
    }, 250);
  };
}

views.loans = async (root) => {
  const f = view.loans;
  const size = 50;
  const load = () => api("/api/loans", { params: { status: f.status, q: f.q, page: f.page, page_size: size } });
  let data = await load();
  if (clampPage(f, data.total, size)) data = await load();
  const tabs = [["open", "On loan"], ["overdue", "Overdue"], ["returned", "Returned"], ["unpaid", "Fines due"], ["", "All"]];
  const s = state.settings;
  const rows = data.items.map((l) => {
    let actions = "";
    if (l.status !== "returned") {
      if (l.status === "active" && l.renewals < s.max_renewals) actions += `<button class="small" data-do="renew" data-id="${l.id}">Renew</button>`;
      if (isStaff()) actions += `<button class="small primary" data-do="return" data-id="${l.id}">Return</button>`;
    } else if (isStaff() && l.fine && !l.fine_paid) {
      actions = `<button class="small primary" data-do="pay" data-id="${l.id}">Collect ${money(l.fine)}</button>`;
    }
    return `<tr><td><strong>${esc(l.book_title)}</strong><div class="sub">${esc(l.book_author)}</div></td>
      ${isStaff() ? `<td>${esc(l.user_name)}<div class="sub">${esc(l.user_email)}</div></td>` : ""}
      <td>${day(l.issued_at)}</td>
      <td>${day(l.due_at)}${l.renewals ? `<div class="sub">renewed ${l.renewals}×</div>` : ""}</td>
      <td>${l.returned_at ? day(l.returned_at) : ""}</td>
      <td>${loanBadge(l)}${l.fine ? `<div class="sub">Fine ${money(l.fine)}${l.status === "returned" ? (l.fine_paid ? " · paid" : " · unpaid") : " so far"}</div>` : ""}</td>
      <td class="actions">${actions}</td></tr>`;
  });
  root.innerHTML = `<div class="bar"><h1>${isStaff() ? "Loans" : "My loans"}</h1>
      <div class="tabs">${tabs.map(([k, label]) => `<button data-tab="${k}" class="${f.status === k ? "on" : ""}">${label}</button>`).join("")}</div>
      ${isStaff() ? `<input type="search" id="q" placeholder="Search book or member" value="${esc(f.q)}" aria-label="Search loans">` : ""}</div>
    ${isStaff() ? "" : `<p class="sub">Loans last ${s.loan_days} days, up to ${s.max_loans} books at a time. Late returns cost ${money(s.fine_per_day)} per day.</p>`}
    ${table(isStaff() ? ["Book", "Member", "Issued", "Due", "Returned", "Status", ""] : ["Book", "Issued", "Due", "Returned", "Status", ""], rows, "No loans here.")}
    ${pager(data.total, f.page, size)}`;
  if ($("#q", root)) bindSearch(root, "#q", (v) => Object.assign(f, { q: v, page: 1 }));
  root.onclick = (ev) => {
    const d = ev.target.dataset;
    if (d.tab !== undefined) { Object.assign(f, { status: d.tab, page: 1 }); return render(); }
    if (d.page) { f.page = Number(d.page); return render(); }
    if (d.do === "return") act(() => returnLoan(d.id));
    if (d.do === "renew") act(async () => { const l = await api(`/api/loans/${d.id}/renew`, { method: "POST" }); toast(`Renewed. Now due ${day(l.due_at)}`); });
    if (d.do === "pay") act(() => api(`/api/loans/${d.id}/pay-fine`, { method: "POST" }), "Fine collected");
  };
};

views.reservations = async (root) => {
  const size = 100;
  const items = [];
  let more = true;
  while (more) {
    const batch = await api("/api/reservations", { params: { limit: size, offset: items.length } });
    items.push(...batch);
    more = batch.length === size;
  }
  const rows = items.map((r) => `<tr><td><strong>${esc(r.book_title)}</strong></td>
    ${isStaff() ? `<td>${esc(r.user_name)}</td>` : ""}
    <td>${day(r.created_at)}</td>
    <td>${r.ready ? `<span class="badge ok">Ready to collect</span>` : `<span class="badge mute">Waiting · #${r.position} in queue</span>`}</td>
    <td class="actions">${isStaff() && r.ready ? `<button class="small primary" data-do="issue" data-id="${r.id}">Issue</button>` : ""}
      <button class="small danger" data-do="cancel" data-id="${r.id}">Cancel</button></td></tr>`);
  root.innerHTML = `<div class="bar"><h1>${isStaff() ? "Reservations" : "My reservations"}</h1></div>
    ${table(isStaff() ? ["Book", "Member", "Reserved", "Status", ""] : ["Book", "Reserved", "Status", ""], rows,
      isStaff() ? "No active reservations." : "You have no reservations. Reserve a book from the catalog when all copies are on loan.")}`;
  root.onclick = (ev) => {
    const d = ev.target.dataset;
    const r = items.find((x) => x.id === Number(d.id));
    if (!r) return;
    if (d.do === "cancel" && confirm(`Cancel the reservation for “${r.book_title}”?`)) act(() => api(`/api/reservations/${r.id}`, { method: "DELETE" }), "Reservation cancelled");
    if (d.do === "issue") act(async () => { const l = await api("/api/loans", { method: "POST", body: { book_id: r.book_id, user_id: r.user_id } }); toast(`Issued to ${r.user_name}. Due ${day(l.due_at)}`); });
  };
};

views.members = async (root) => {
  const f = view.members;
  const items = await api("/api/members", { params: { q: f.q } });
  const rows = items.map((m) => `<tr><td><strong>${esc(m.name)}</strong><div class="sub">${esc(m.email)}${m.phone ? " · " + esc(m.phone) : ""}</div></td>
    <td>${m.role === "librarian" ? `<span class="badge info">Librarian</span>` : "Member"}</td>
    <td>${m.active_loans}</td><td>${m.unpaid_fines ? `<span class="badge warn">${money(m.unpaid_fines)}</span>` : "–"}</td>
    <td>${m.active ? `<span class="badge ok">Active</span>` : `<span class="badge mute">Deactivated</span>`}</td>
    <td class="actions"><button class="small" data-do="edit" data-id="${m.id}">Edit</button>
      ${m.id === state.user.id ? "" : `<button class="small ${m.active ? "danger" : ""}" data-do="toggle" data-id="${m.id}">${m.active ? "Deactivate" : "Activate"}</button>`}</td></tr>`);
  root.innerHTML = `<div class="bar"><h1>Members</h1>
      <input type="search" id="q" placeholder="Search name, email or phone" value="${esc(f.q)}" aria-label="Search members">
      <button class="primary" id="add">Add member</button></div>
    ${table(["Member", "Role", "On loan", "Fines due", "Status", ""], rows, f.q ? "No members match." : "No members yet.")}`;
  bindSearch(root, "#q", (v) => (f.q = v));
  $("#add", root).onclick = () => memberForm();
  root.onclick = (ev) => {
    const d = ev.target.dataset;
    const m = items.find((x) => x.id === Number(d.id));
    if (!m) return;
    if (d.do === "edit") memberForm(m);
    if (d.do === "toggle") act(() => api(`/api/members/${m.id}`, { method: "PUT", body: { active: !m.active } }), m.active ? "Member deactivated" : "Member activated");
  };
};

/* ---------- shell ---------- */

function renderLogin() {
  app.innerHTML = `<form class="card login"><h1>Library</h1><p>Sign in to continue.</p>
    ${field("Email", "email", "", 'type="email" required autofocus autocomplete="username"')}
    ${field("Password", "password", "", 'type="password" required autocomplete="current-password"')}
    <div class="buttons"><button class="primary" type="submit">Sign in</button></div><div class="error"></div></form>`;
  const form = $("form", app);
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    try {
      const data = await api("/api/auth/login", { method: "POST", body: Object.fromEntries(new FormData(form)) });
      state.token = data.access_token;
      state.user = data.user;
      localStorage.setItem("token", state.token);
      state.settings = await api("/api/settings").catch(() => ({}));
      location.hash = "";
      await render();
    } catch (e) {
      $(".error", form).textContent = e.message;
    }
  };
}

let renderSeq = 0;
async function render() {
  const seq = ++renderSeq;
  if (!state.user) return renderLogin();
  const tabs = isStaff()
    ? [["dashboard", "Dashboard"], ["books", "Catalog"], ["loans", "Loans"], ["reservations", "Reservations"], ["members", "Members"]]
    : [["books", "Catalog"], ["loans", "My loans"], ["reservations", "My reservations"]];
  let name = location.hash.slice(1);
  if (!tabs.some(([k]) => k === name)) name = tabs[0][0];
  const root = document.createElement("main");
  try {
    await views[name](root);
  } catch (e) {
    if (!state.user) return;
    root.innerHTML = `<div class="card empty">Could not load this page: ${esc(e.message)}</div>`;
  }
  if (seq !== renderSeq || !state.user) return;
  app.innerHTML = `<header class="top"><div class="logo">Library</div>
    <nav>${tabs.map(([k, label]) => `<a href="#${k}" class="${k === name ? "active" : ""}">${label}</a>`).join("")}</nav>
    <div class="who"><span>${esc(state.user.name)}</span><button class="small" id="pw">Password</button><button class="small" id="out">Sign out</button></div></header>`;
  app.append(root);
  $("#pw").onclick = passwordForm;
  $("#out").onclick = signOut;
}

window.addEventListener("hashchange", render);

(async function start() {
  if (state.token) {
    try {
      state.user = await api("/api/auth/me");
    } catch {
      localStorage.removeItem("token");
      state.token = null;
    }
  }
  if (state.user) state.settings = await api("/api/settings").catch(() => ({}));
  render();
})();
