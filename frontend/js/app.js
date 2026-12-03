import {
  apiRequest,
  clearAuth,
  downloadCsv,
  getStoredToken,
  setSessionExpiredHandler,
  storeAuth,
} from "./api.js";
import {
  DAYS_OF_WEEK,
  SEMESTERS,
  cardBorderClass,
  classifyTimingState,
  closeModal,
  detectPlatformLabel,
  escapeHtml,
  formatSemester,
  getTodayContext,
  isSafeHttpUrl,
  openModal,
  roleBadgeClass,
  roleDisplayName,
  showConfirmDialog,
  showToast,
  statusBadgeClass,
} from "./ui.js";

const state = {
  user: null,
  catalog: null,
  coordRoutines: [],
  teacherRoutines: [],
  studentRoutines: [],
  studentProfile: null, // { name, batch, semester }
  viewMode: "grid",
  activeTab: "student-portal",
  coordPane: "routines",
  inactivityMinutes: 15,
  secondsRemaining: 15 * 60,
  idleTimerId: null,
  sessionLocked: false,
  mobileSelectedDay: "All",
  studentMobileDay: "All",
};

const els = {
  loginView: document.getElementById("login-view"),
  appShell: document.getElementById("app-shell"),
  tabBtnSignin: document.getElementById("tab-btn-signin"),
  tabBtnSignup: document.getElementById("tab-btn-signup"),
  loginForm: document.getElementById("login-form"),
  registerForm: document.getElementById("register-form"),
  loginSemester: document.getElementById("login-semester"),
  loginUser: document.getElementById("login-username"),
  loginPass: document.getElementById("login-password"),
  loginError: document.getElementById("login-error"),
  loginSuccess: document.getElementById("login-success"),
  registerError: document.getElementById("register-error"),
  togglePassBtn: document.getElementById("toggle-password-btn"),
  mainNav: document.getElementById("main-nav"),
  mobileMenuBtn: document.getElementById("mobile-menu-btn"),
  navUnreadBadge: document.getElementById("nav-unread-badge"),
  sessionTimerText: document.getElementById("session-timer-text"),
  lockSessionBtn: document.getElementById("lock-session-btn"),
  logoutBtn: document.getElementById("logout-btn"),
  userDisplayName: document.getElementById("user-display-name"),
  userDisplayRole: document.getElementById("user-display-role"),
  portalAuthError: document.getElementById("portal-auth-error"),
};

document.addEventListener("DOMContentLoaded", () => {
  bindStaticEvents();
  setSessionExpiredHandler((msg) => {
    lockSessionUI(msg || "Session expired due to inactivity. Please re-authenticate.");
  });
  // Always start on the Login page on application open (no pre-logged-in bypass)
  clearAuth();
  showLoginView();
});

function bindStaticEvents() {
  // Auth tab switching (Sign In / Create Account)
  els.tabBtnSignin.addEventListener("click", () => switchAuthForm("signin"));
  els.tabBtnSignup.addEventListener("click", () => switchAuthForm("signup"));

  // Password visibility toggle
  els.togglePassBtn.addEventListener("click", () => {
    const isPwd = els.loginPass.type === "password";
    els.loginPass.type = isPwd ? "text" : "password";
    els.togglePassBtn.textContent = isPwd ? "Hide" : "Show";
  });

  // Sign In submit
  els.loginForm.addEventListener("submit", handleLoginSubmit);

  // Create Account submit
  els.registerForm.addEventListener("submit", handleRegisterSubmit);

  // Mobile menu toggle
  els.mobileMenuBtn.addEventListener("click", () => {
    els.mainNav.classList.toggle("open");
  });

  // Top navigation tabs & portals
  document.querySelectorAll(".nav-tab").forEach((tab) => {
    tab.addEventListener("click", async () => {
      await switchTab(tab.dataset.tab);
      els.mainNav.classList.remove("open");
    });
  });

  // Coordinator sub-tabs (Routines / Batches / Instructors)
  document.querySelectorAll("[data-coord-pane]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await switchCoordPane(btn.dataset.coordPane);
    });
  });

  // Logout & Lock session
  els.logoutBtn.addEventListener("click", () => handleLogout(false));
  els.lockSessionBtn.addEventListener("click", () => {
    lockSessionUI("Session locked manually. Enter your password to unlock.");
  });

  // Re-auth modal
  document.getElementById("reauth-form").addEventListener("submit", handleReauthSubmit);
  document.getElementById("reauth-signout-btn").addEventListener("click", async () => {
    closeModal("reauth-modal");
    state.sessionLocked = false;
    await handleLogout(true);
  });

  // Close modal buttons
  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.getAttribute("data-close-modal");
      if (id !== "confirm-modal") closeModal(id);
    });
  });

  // Student Portal profile & filters
  document.getElementById("student-profile-form").addEventListener("submit", handleStudentProfileSubmit);
  document.getElementById("btn-student-edit-profile").addEventListener("click", () => {
    document.getElementById("student-prompt-card").classList.remove("hidden");
    document.getElementById("student-routine-section").classList.add("hidden");
    document.getElementById("btn-student-csv").classList.add("hidden");
    document.getElementById("btn-student-print").classList.add("hidden");
  });
  ["sf-search", "sf-day", "sf-status"].forEach((id) => {
    const el = document.getElementById(id);
    el.addEventListener(id === "sf-search" ? "input" : "change", () => {
      if (id === "sf-day") {
        state.studentMobileDay = el.value;
        renderStudentMobileDayPills();
      }
      loadStudentRoutines();
    });
  });
  document.getElementById("btn-student-csv").addEventListener("click", () => {
    if (!state.studentProfile) return;
    const params = new URLSearchParams({
      semester: String(state.studentProfile.semester),
      batch_section: state.studentProfile.batch,
    });
    downloadCsv(
      `/api/reports/export/csv?${params.toString()}`,
      `classflow_routine_sem${state.studentProfile.semester}_${state.studentProfile.batch}.csv`
    )
      .then(() => showToast("Student timetable exported to CSV.", "success"))
      .catch((err) => showToast(err.message, "error"));
  });
  document.getElementById("btn-student-print").addEventListener("click", () => {
    updatePrintSubtitle("student");
    window.print();
  });

  // Teacher Portal filters & exports
  ["tf-search", "tf-semester", "tf-instructor", "tf-batch", "tf-day", "tf-status"].forEach((id) => {
    const el = document.getElementById(id);
    el.addEventListener(id === "tf-search" ? "input" : "change", loadTeacherRoutines);
  });
  document.getElementById("btn-teacher-csv").addEventListener("click", () => {
    const params = buildTeacherFilterParams();
    const sem = document.getElementById("tf-semester").value || "all";
    downloadCsv(`/api/reports/export/csv?${params.toString()}`, `classflow_teacher_sem${sem}.csv`)
      .then(() => showToast("Teacher timetable exported to CSV.", "success"))
      .catch((err) => showToast(err.message, "error"));
  });
  document.getElementById("btn-teacher-print").addEventListener("click", () => {
    updatePrintSubtitle("teacher");
    window.print();
  });

  // Coordinator Portal filters & actions
  [
    "filter-search",
    "filter-semester",
    "filter-batch",
    "filter-instructor",
    "filter-day",
    "filter-status",
    "filter-date",
    "filter-include-drafts",
  ].forEach((id) => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener(id === "filter-search" ? "input" : "change", () => {
        if (id === "filter-day") {
          state.mobileSelectedDay = el.value;
          renderMobileDayPills();
        }
        loadCoordRoutines();
      });
    }
  });

  document.getElementById("btn-reset-filters").addEventListener("click", () => {
    document.getElementById("filter-search").value = "";
    document.getElementById("filter-semester").value = "";
    document.getElementById("filter-batch").value = "All";
    document.getElementById("filter-instructor").value = "";
    document.getElementById("filter-day").value = "All";
    document.getElementById("filter-status").value = "All";
    document.getElementById("filter-date").value = "";
    state.mobileSelectedDay = "All";
    renderMobileDayPills();
    loadCoordRoutines();
  });

  document.querySelectorAll(".view-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".view-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.viewMode = btn.dataset.view;
      renderCoordTimetable();
    });
  });

  document.getElementById("btn-add-routine").addEventListener("click", () => openRoutineModal("create"));
  document.getElementById("btn-add-extra").addEventListener("click", () => openRoutineModal("extra"));
  document.getElementById("btn-export-csv").addEventListener("click", exportCoordCsv);
  document.getElementById("btn-print-timetable").addEventListener("click", () => {
    updatePrintSubtitle("coordinator");
    window.print();
  });

  // Coordinator Batch & Instructor Management Forms
  document.getElementById("add-batch-form").addEventListener("submit", handleAddBatchSubmit);
  document.getElementById("add-instructor-form").addEventListener("submit", handleAddInstructorSubmit);

  // Routine form events
  document.getElementById("routine-form").addEventListener("submit", handleRoutineSubmit);
  document.getElementById("rf-semester").addEventListener("change", () => {
    populateCourseDropdownForSemester(Number(document.getElementById("rf-semester").value));
    previewRoutineConflicts();
  });
  document.getElementById("rf-slot-preset").addEventListener("change", (e) => {
    const val = e.target.value;
    if (val && val.includes("-")) {
      const [s, en] = val.split("-");
      document.getElementById("rf-start").value = s;
      document.getElementById("rf-end").value = en;
      previewRoutineConflicts();
    }
  });
  document.getElementById("rf-date").addEventListener("change", (e) => {
    syncDayFromDateInput(e.target.value, "rf-day");
    previewRoutineConflicts();
  });
  ["rf-instructor", "rf-batch", "rf-day", "rf-start", "rf-end", "rf-status"].forEach((id) => {
    document.getElementById(id).addEventListener("change", previewRoutineConflicts);
  });

  // Reschedule form events
  document.getElementById("reschedule-form").addEventListener("submit", handleRescheduleSubmit);
  document.getElementById("rs-date").addEventListener("change", (e) => {
    syncDayFromDateInput(e.target.value, "rs-day");
    previewRescheduleConflicts();
  });
  ["rs-day", "rs-start", "rs-end"].forEach((id) => {
    document.getElementById(id).addEventListener("change", previewRescheduleConflicts);
  });

  // Notifications controls
  document.getElementById("notif-unread-only").addEventListener("change", loadNotifications);
  document.getElementById("notif-semester-filter").addEventListener("change", loadNotifications);
  document.getElementById("notif-category-filter").addEventListener("change", loadNotifications);
  document.getElementById("btn-mark-all-read").addEventListener("click", async () => {
    try {
      await apiRequest("/api/notifications/read-all", { method: "POST" });
      showToast("All notifications marked as read.", "success");
      await loadNotifications();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Reports & Audit controls
  document.getElementById("report-semester-filter").addEventListener("change", loadReports);
  document.getElementById("report-batch-filter").addEventListener("change", loadReports);
  document.getElementById("btn-report-csv").addEventListener("click", () => {
    const sem = document.getElementById("report-semester-filter").value;
    const batch = document.getElementById("report-batch-filter").value;
    const params = new URLSearchParams();
    if (sem) params.set("semester", sem);
    if (batch && batch !== "All") params.set("batch_section", batch);
    downloadCsv(`/api/reports/export/csv?${params.toString()}`, `classflow_report_${sem || "all"}.csv`)
      .then(() => showToast("CSV report downloaded.", "success"))
      .catch((err) => showToast(err.message, "error"));
  });
  document.getElementById("btn-report-print").addEventListener("click", () => {
    updatePrintSubtitle("reports");
    window.print();
  });
  document.getElementById("audit-action-filter").addEventListener("change", loadAuditLogs);
  document.getElementById("btn-refresh-audit").addEventListener("click", loadAuditLogs);

  ["click", "keydown", "mousemove", "touchstart"].forEach((evt) => {
    document.addEventListener(evt, resetIdleCounter, { passive: true });
  });
}

// ---------------- Auth Views & Handlers ----------------
function switchAuthForm(mode) {
  const isSignIn = mode === "signin";
  els.tabBtnSignin.classList.toggle("active", isSignIn);
  els.tabBtnSignup.classList.toggle("active", !isSignIn);
  els.loginForm.classList.toggle("hidden", !isSignIn);
  els.registerForm.classList.toggle("hidden", isSignIn);
  els.loginError.classList.add("hidden");
  els.registerError.classList.add("hidden");
  if (!isSignIn) els.loginSuccess.classList.add("hidden");
}

function showLoginView() {
  stopIdleTimer();
  state.user = null;
  state.studentProfile = null;
  els.appShell.classList.add("hidden");
  els.loginView.classList.remove("hidden");
  els.loginError.classList.add("hidden");
  els.loginSuccess.classList.add("hidden");
  els.registerError.classList.add("hidden");
  els.loginForm.reset();
  els.registerForm.reset();
  switchAuthForm("signin");
}

async function handleLoginSubmit(e) {
  e.preventDefault();
  els.loginError.classList.add("hidden");
  els.loginSuccess.classList.add("hidden");

  const semester = Number(els.loginSemester.value);
  const username = els.loginUser.value.trim();
  const password = els.loginPass.value;

  if (!semester || semester < 1 || semester > 8) {
    showInlineError(els.loginError, "Please select your Semester (1st to 8th).");
    return;
  }
  if (!username || !password) {
    showInlineError(els.loginError, "Please enter your username or email and password.");
    return;
  }

  const submitBtn = document.getElementById("login-submit-btn");
  submitBtn.disabled = true;
  submitBtn.textContent = "Signing in...";
  try {
    const data = await apiRequest("/api/auth/login", {
      method: "POST",
      body: { username, password, semester },
      skipAuthHandling: true,
    });
    state.user = data.user;
    state.inactivityMinutes = data.inactivity_timeout_minutes || 15;
    storeAuth(data.token, data.user);
    els.loginPass.value = "";
    showToast(`Signed in to ClassFlow (${roleDisplayName(data.user.role)} • ${formatSemester(data.user.semester)}).`, "success");
    await enterAuthenticatedApp();
  } catch (err) {
    showInlineError(els.loginError, err.message);
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = "Sign In to ClassFlow";
  }
}

async function handleRegisterSubmit(e) {
  e.preventDefault();
  els.registerError.classList.add("hidden");

  const role = document.getElementById("reg-role").value;
  const semester = Number(document.getElementById("reg-semester").value);
  const username = document.getElementById("reg-username").value.trim();
  const email = document.getElementById("reg-email").value.trim();
  const password = document.getElementById("reg-password").value;

  if (!semester || semester < 1 || semester > 8) {
    showInlineError(els.registerError, "Please select a Semester (1st to 8th).");
    return;
  }
  if (username.length < 3) {
    showInlineError(els.registerError, "Username must be at least 3 characters.");
    return;
  }
  if (password.length < 6) {
    showInlineError(els.registerError, "Password must be at least 6 characters.");
    return;
  }

  const submitBtn = document.getElementById("register-submit-btn");
  submitBtn.disabled = true;
  submitBtn.textContent = "Creating account...";
  try {
    const res = await apiRequest("/api/auth/register", {
      method: "POST",
      body: { username, email: email || null, password, role, semester },
      skipAuthHandling: true,
    });
    els.registerForm.reset();
    switchAuthForm("signin");
    els.loginSemester.value = String(res.user.semester);
    els.loginUser.value = res.user.username;
    els.loginPass.value = "";
    showInlineError(els.loginSuccess, res.message);
    els.loginPass.focus();
  } catch (err) {
    showInlineError(els.registerError, err.message);
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = "Create ClassFlow Account";
  }
}

async function enterAuthenticatedApp() {
  els.loginView.classList.add("hidden");
  els.appShell.classList.remove("hidden");
  els.portalAuthError.classList.add("hidden");
  state.sessionLocked = false;
  state.studentProfile = null;

  const user = state.user;
  // Never display any pre-given student name; show account username + role + active semester
  els.userDisplayName.textContent = user.username;
  els.userDisplayRole.textContent = `${roleDisplayName(user.role)} • ${formatSemester(user.semester)}`;
  els.userDisplayRole.className = `role-badge ${roleBadgeClass(user.role)}`;

  const isCoordinator = user.role === "coordinator";
  document.querySelectorAll(".coordinator-only").forEach((el) => {
    el.classList.toggle("hidden", !isCoordinator);
  });

  // Update portal lock indicators based on role hierarchy
  const allowed = user.allowed_portals || [user.role];
  document.querySelectorAll(".portal-nav-btn").forEach((btn) => {
    const portal = btn.dataset.portal;
    const isAllowed = allowed.includes(portal);
    btn.classList.toggle("locked-tab", !isAllowed);
    const lockEl = btn.querySelector(".lock-icon");
    if (lockEl) lockEl.classList.toggle("hidden", isAllowed);
  });

  await loadCatalog();

  // Initialize semester filter defaults to login semester
  document.getElementById("tf-semester").value = String(user.semester);
  document.getElementById("filter-semester").value = String(user.semester);
  document.getElementById("report-semester-filter").value = String(user.semester);

  // Reset student prompt cleanly (blank Name, blank Batch, login Semester pre-filled)
  resetStudentPrompt();

  renderMobileDayPills();
  startIdleTimer();

  const defaultTab =
    user.role === "coordinator"
      ? "coordinator-portal"
      : user.role === "teacher"
      ? "teacher-portal"
      : "student-portal";
  await switchTab(defaultTab);
  await refreshNotificationBadge();
}

function resetStudentPrompt() {
  document.getElementById("sp-name").value = "";
  document.getElementById("sp-batch").value = "";
  document.getElementById("sp-semester").value = String(state.user?.semester || 1);
  document.getElementById("sp-error").classList.add("hidden");
  document.getElementById("student-prompt-card").classList.remove("hidden");
  document.getElementById("student-routine-section").classList.add("hidden");
  document.getElementById("btn-student-csv").classList.add("hidden");
  document.getElementById("btn-student-print").classList.add("hidden");
}

async function handleLogout(silent = false) {
  try {
    if (getStoredToken()) {
      await apiRequest("/api/auth/logout", { method: "POST", skipAuthHandling: true });
    }
  } catch {
    // Ignore errors during cleanup
  }
  clearAuth();
  if (!silent) showToast("Signed out of ClassFlow.", "info");
  showLoginView();
}

function startIdleTimer() {
  stopIdleTimer();
  state.secondsRemaining = state.inactivityMinutes * 60;
  updateSessionTimerDisplay();
  state.idleTimerId = setInterval(() => {
    if (state.sessionLocked || !state.user) return;
    state.secondsRemaining -= 1;
    updateSessionTimerDisplay();
    if (state.secondsRemaining <= 0) {
      lockSessionUI("Your session timed out due to inactivity. Please re-authenticate.");
    }
  }, 1000);
}

function stopIdleTimer() {
  if (state.idleTimerId) {
    clearInterval(state.idleTimerId);
    state.idleTimerId = null;
  }
}

function resetIdleCounter() {
  if (!state.user || state.sessionLocked) return;
  state.secondsRemaining = state.inactivityMinutes * 60;
}

function updateSessionTimerDisplay() {
  const mins = Math.floor(Math.max(0, state.secondsRemaining) / 60);
  const secs = Math.max(0, state.secondsRemaining) % 60;
  els.sessionTimerText.textContent = `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function lockSessionUI(message) {
  if (!state.user || state.sessionLocked) return;
  state.sessionLocked = true;
  document.getElementById("reauth-message").textContent = message;
  document.getElementById("reauth-username").value = state.user.username;
  document.getElementById("reauth-password").value = "";
  document.getElementById("reauth-error").classList.add("hidden");
  openModal("reauth-modal");
  document.getElementById("reauth-password").focus();
}

async function handleReauthSubmit(e) {
  e.preventDefault();
  const errEl = document.getElementById("reauth-error");
  errEl.classList.add("hidden");
  const password = document.getElementById("reauth-password").value;
  if (!password) {
    showInlineError(errEl, "Please enter your password.");
    return;
  }
  try {
    const res = await apiRequest("/api/auth/reauth", {
      method: "POST",
      body: { username: state.user.username, password, semester: state.user.semester },
      skipAuthHandling: true,
    });
    storeAuth(res.token, res.user);
    state.user = res.user;
    state.sessionLocked = false;
    state.secondsRemaining = (res.inactivity_timeout_minutes || state.inactivityMinutes) * 60;
    closeModal("reauth-modal");
    showToast("Session unlocked.", "success");
    await switchTab(state.activeTab);
  } catch (err) {
    showInlineError(errEl, err.message);
  }
}

// ---------------- Strict Role-Based Tab / Portal Switching ----------------
async function switchTab(tabName) {
  els.portalAuthError.classList.add("hidden");

  // Enforce backend + frontend portal access checks for student / teacher / coordinator portals
  const portalMap = {
    "student-portal": "student",
    "teacher-portal": "teacher",
    "coordinator-portal": "coordinator",
  };

  if (portalMap[tabName]) {
    const portalKey = portalMap[tabName];
    try {
      await apiRequest(`/api/portals/${portalKey}`);
    } catch (err) {
      showInlineError(els.portalAuthError, err.message);
      showToast(err.message, "error");
      return;
    }
  }

  if (tabName === "audit" && state.user?.role !== "coordinator") {
    const msg = "Access denied. Only Coordinators can view security audit logs.";
    showInlineError(els.portalAuthError, msg);
    showToast(msg, "error");
    return;
  }

  state.activeTab = tabName;

  document.querySelectorAll(".nav-tab").forEach((t) => {
    t.classList.toggle("active", t.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("hidden", p.id !== `tab-${tabName}`);
    p.classList.toggle("active", p.id === `tab-${tabName}`);
  });

  if (tabName === "student-portal") {
    if (state.studentProfile) await loadStudentRoutines();
  } else if (tabName === "teacher-portal") {
    await loadTeacherRoutines();
  } else if (tabName === "coordinator-portal") {
    await switchCoordPane(state.coordPane);
  } else if (tabName === "notifications") {
    await loadNotifications();
  } else if (tabName === "reports") {
    await loadReports();
  } else if (tabName === "audit") {
    await loadAuditLogs();
  }
}

async function switchCoordPane(pane) {
  state.coordPane = pane;
  document.querySelectorAll("[data-coord-pane]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.coordPane === pane);
  });
  document.querySelectorAll(".coord-pane").forEach((el) => {
    el.classList.toggle("hidden", el.id !== `coord-pane-${pane}`);
  });

  if (pane === "routines") await loadCoordRoutines();
  else if (pane === "batches") await loadBatchesManagement();
  else if (pane === "instructors") await loadInstructorsManagement();
}

// ---------------- Catalog Synchronization ----------------
async function loadCatalog() {
  const cat = await apiRequest("/api/routines/catalog");
  state.catalog = cat;

  // Populate semester dropdowns (1st - 8th)
  const semFilterIds = ["tf-semester", "filter-semester", "notif-semester-filter", "report-semester-filter"];
  semFilterIds.forEach((id) => {
    const el = document.getElementById(id);
    const prev = el.value;
    el.innerHTML = `<option value="">All Semesters (1–8)</option>`;
    SEMESTERS.forEach((s) => {
      el.insertAdjacentHTML("beforeend", `<option value="${s}">${formatSemester(s)}</option>`);
    });
    if (prev) el.value = prev;
  });

  const rfSem = document.getElementById("rf-semester");
  rfSem.innerHTML = "";
  SEMESTERS.forEach((s) => {
    rfSem.insertAdjacentHTML("beforeend", `<option value="${s}">${formatSemester(s)}</option>`);
  });

  // Batches dropdowns
  const spBatch = document.getElementById("sp-batch");
  const prevSpBatch = spBatch.value;
  spBatch.innerHTML = `<option value="">Select Batch...</option>`;
  cat.batches.forEach((b) => {
    spBatch.insertAdjacentHTML("beforeend", `<option value="${escapeHtml(b.name)}">${escapeHtml(b.name)} (${escapeHtml(b.department)})</option>`);
  });
  if (prevSpBatch && cat.batches.some((b) => b.name === prevSpBatch)) spBatch.value = prevSpBatch;

  ["tf-batch", "filter-batch", "report-batch-filter"].forEach((id) => {
    const el = document.getElementById(id);
    const prev = el.value;
    el.innerHTML = `<option value="All">All Batches</option>`;
    cat.batches.forEach((b) => {
      el.insertAdjacentHTML("beforeend", `<option value="${escapeHtml(b.name)}">${escapeHtml(b.name)} (${escapeHtml(b.department)})</option>`);
    });
    if (prev && (prev === "All" || cat.batches.some((b) => b.name === prev))) el.value = prev;
  });

  const rfBatch = document.getElementById("rf-batch");
  rfBatch.innerHTML = "";
  cat.batches.forEach((b) => {
    rfBatch.insertAdjacentHTML("beforeend", `<option value="${b.id}">${escapeHtml(b.name)} — ${escapeHtml(b.department)}</option>`);
  });

  // Instructors dropdowns
  ["tf-instructor", "filter-instructor"].forEach((id) => {
    const el = document.getElementById(id);
    const prev = el.value;
    el.innerHTML = `<option value="">All Instructors</option>`;
    cat.instructors.forEach((i) => {
      el.insertAdjacentHTML("beforeend", `<option value="${i.id}">${escapeHtml(i.full_name)}</option>`);
    });
    if (prev) el.value = prev;
  });

  const rfInst = document.getElementById("rf-instructor");
  rfInst.innerHTML = "";
  cat.instructors.forEach((i) => {
    rfInst.insertAdjacentHTML("beforeend", `<option value="${i.id}">${escapeHtml(i.full_name)} (${escapeHtml(i.department)})</option>`);
  });

  // Courses & Standard slots
  populateCourseDropdownForSemester(Number(rfSem.value || 1));

  const rfSlot = document.getElementById("rf-slot-preset");
  rfSlot.innerHTML = `<option value="">Custom time...</option>`;
  cat.standard_slots.forEach((s) => {
    rfSlot.insertAdjacentHTML("beforeend", `<option value="${s.start_time}-${s.end_time}">${s.start_time} – ${s.end_time}</option>`);
  });
}

function populateCourseDropdownForSemester(sem, selectedCourseId = null) {
  const rfCourse = document.getElementById("rf-course");
  if (!state.catalog) return;
  const matching = state.catalog.courses.filter((c) => c.semester === sem);
  const others = state.catalog.courses.filter((c) => c.semester !== sem);

  rfCourse.innerHTML = "";
  if (matching.length) {
    const grp = document.createElement("optgroup");
    grp.label = `${formatSemester(sem)} Courses`;
    matching.forEach((c) => {
      const opt = document.createElement("option");
      opt.value = String(c.id);
      opt.textContent = `${c.code} — ${c.name}`;
      grp.appendChild(opt);
    });
    rfCourse.appendChild(grp);
  }
  if (others.length) {
    const grp = document.createElement("optgroup");
    grp.label = "Other Semester Courses";
    others.forEach((c) => {
      const opt = document.createElement("option");
      opt.value = String(c.id);
      opt.textContent = `[${formatSemester(c.semester)}] ${c.code} — ${c.name}`;
      grp.appendChild(opt);
    });
    rfCourse.appendChild(grp);
  }
  if (selectedCourseId) rfCourse.value = String(selectedCourseId);
}

// ---------------- Student Portal (Dynamic Profile & Tailored Routine) ----------------
async function handleStudentProfileSubmit(e) {
  e.preventDefault();
  const errEl = document.getElementById("sp-error");
  errEl.classList.add("hidden");

  const name = document.getElementById("sp-name").value.trim();
  const batch = document.getElementById("sp-batch").value;
  const semester = Number(document.getElementById("sp-semester").value);

  if (name.length < 2) {
    showInlineError(errEl, "Please enter your Name.");
    return;
  }
  if (!batch) {
    showInlineError(errEl, "Please select your Batch / Section.");
    return;
  }
  if (!semester || semester < 1 || semester > 8) {
    showInlineError(errEl, "Please select your Semester (1st to 8th).");
    return;
  }

  state.studentProfile = { name, batch, semester };
  document.getElementById("student-prompt-card").classList.add("hidden");
  document.getElementById("student-routine-section").classList.remove("hidden");
  document.getElementById("btn-student-csv").classList.remove("hidden");
  document.getElementById("btn-student-print").classList.remove("hidden");

  document.getElementById("student-summary-bar").innerHTML = `
    <div>
      <strong>Student:</strong> ${escapeHtml(name)} &nbsp;&bull;&nbsp;
      <strong>Batch:</strong> ${escapeHtml(batch)} &nbsp;&bull;&nbsp;
      <strong>Semester:</strong> ${escapeHtml(formatSemester(semester))}
    </div>
    <span class="role-badge role-student">Personalized Timetable</span>
  `;

  renderStudentMobileDayPills();
  await loadStudentRoutines();
}

function renderStudentMobileDayPills() {
  const container = document.getElementById("student-mobile-day-pills");
  const days = ["All", ...DAYS_OF_WEEK];
  container.innerHTML = days
    .map(
      (d) =>
        `<button type="button" class="day-pill ${state.studentMobileDay === d ? "active" : ""}" data-day="${d}">${
          d === "All" ? "All Days" : d.slice(0, 3)
        }</button>`
    )
    .join("");
  container.querySelectorAll(".day-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      state.studentMobileDay = pill.dataset.day;
      document.getElementById("sf-day").value = pill.dataset.day;
      renderStudentMobileDayPills();
      loadStudentRoutines();
    });
  });
}

async function loadStudentRoutines() {
  if (!state.studentProfile) return;
  const params = new URLSearchParams({
    semester: String(state.studentProfile.semester),
    batch_section: state.studentProfile.batch,
  });
  const search = document.getElementById("sf-search").value.trim();
  const day = document.getElementById("sf-day").value;
  const statusVal = document.getElementById("sf-status").value;
  if (search) params.set("search", search);
  if (day && day !== "All") params.set("day_of_week", day);
  if (statusVal && statusVal !== "All") params.set("status", statusVal);

  try {
    const res = await apiRequest(`/api/routines?${params.toString()}`);
    state.studentRoutines = res.items || [];
    renderLiveBannerInto(document.getElementById("student-live-banner"), state.studentRoutines);
    renderReadOnlyTimetable(
      document.getElementById("student-timetable-results"),
      state.studentRoutines,
      document.getElementById("sf-day").value
    );
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ---------------- Teacher Portal ----------------
function buildTeacherFilterParams() {
  const params = new URLSearchParams();
  const search = document.getElementById("tf-search").value.trim();
  const sem = document.getElementById("tf-semester").value;
  const inst = document.getElementById("tf-instructor").value;
  const batch = document.getElementById("tf-batch").value;
  const day = document.getElementById("tf-day").value;
  const st = document.getElementById("tf-status").value;
  if (search) params.set("search", search);
  if (sem) params.set("semester", sem);
  if (inst) params.set("instructor_id", inst);
  if (batch && batch !== "All") params.set("batch_section", batch);
  if (day && day !== "All") params.set("day_of_week", day);
  if (st && st !== "All") params.set("status", st);
  return params;
}

async function loadTeacherRoutines() {
  const params = buildTeacherFilterParams();
  try {
    const res = await apiRequest(`/api/routines?${params.toString()}`);
    state.teacherRoutines = res.items || [];
    renderLiveBannerInto(document.getElementById("teacher-live-banner"), state.teacherRoutines);
    renderReadOnlyTimetable(
      document.getElementById("teacher-timetable-results"),
      state.teacherRoutines,
      document.getElementById("tf-day").value
    );
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderReadOnlyTimetable(container, items, selectedDay) {
  if (!items.length) {
    container.innerHTML = `
      <div class="empty-state">
        <strong>No published classes found for the selected filters.</strong>
        <p class="muted-text">Try selecting another semester, batch, or day.</p>
      </div>
    `;
    return;
  }
  const today = getTodayContext();
  const isMobile = window.innerWidth <= 820;
  if (isMobile) {
    container.innerHTML = `<div class="cards-list-grid">${items.map((r) => renderRoutineCard(r, today, true, false)).join("")}</div>`;
  } else {
    const daysToShow = selectedDay && selectedDay !== "All" ? [selectedDay] : DAYS_OF_WEEK;
    const colsHtml = daysToShow
      .map((day) => {
        const dayItems = items.filter((r) => r.day_of_week === day);
        const isToday = day === today.dayName;
        return `
          <div class="day-column ${isToday ? "today-col" : ""}">
            <div class="day-col-header">
              <span>${escapeHtml(day)}</span>
              <span class="muted-text">${dayItems.length} ${dayItems.length === 1 ? "class" : "classes"}</span>
            </div>
            <div class="day-col-body">
              ${
                dayItems.length
                  ? dayItems.map((r) => renderRoutineCard(r, today, false, false)).join("")
                  : `<p class="muted-text" style="text-align:center;padding:1rem 0;">No classes</p>`
              }
            </div>
          </div>
        `;
      })
      .join("");
    container.innerHTML = `<div class="weekly-grid" style="${
      daysToShow.length === 1 ? "grid-template-columns: minmax(280px, 540px);" : ""
    }">${colsHtml}</div>`;
  }
  bindHistoryButtons(container);
}

// ---------------- Coordinator Portal: Routines ----------------
function renderMobileDayPills() {
  const container = document.getElementById("mobile-day-pills");
  const days = ["All", ...DAYS_OF_WEEK];
  container.innerHTML = days
    .map(
      (d) =>
        `<button type="button" class="day-pill ${state.mobileSelectedDay === d ? "active" : ""}" data-day="${d}">${
          d === "All" ? "All Days" : d.slice(0, 3)
        }</button>`
    )
    .join("");
  container.querySelectorAll(".day-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      state.mobileSelectedDay = pill.dataset.day;
      document.getElementById("filter-day").value = pill.dataset.day;
      renderMobileDayPills();
      loadCoordRoutines();
    });
  });
}

function buildCoordFilterParams() {
  const params = new URLSearchParams();
  const search = document.getElementById("filter-search").value.trim();
  const sem = document.getElementById("filter-semester").value;
  const batch = document.getElementById("filter-batch").value;
  const instId = document.getElementById("filter-instructor").value;
  const day = document.getElementById("filter-day").value;
  const statusVal = document.getElementById("filter-status").value;
  const dateVal = document.getElementById("filter-date").value;
  const includeDrafts = document.getElementById("filter-include-drafts").checked;

  if (search) params.set("search", search);
  if (sem) params.set("semester", sem);
  if (batch && batch !== "All") params.set("batch_section", batch);
  if (instId) params.set("instructor_id", instId);
  if (day && day !== "All") params.set("day_of_week", day);
  if (statusVal && statusVal !== "All") params.set("status", statusVal);
  if (dateVal) params.set("specific_date", dateVal);
  params.set("include_drafts", includeDrafts ? "true" : "false");
  return params;
}

async function loadCoordRoutines() {
  const params = buildCoordFilterParams();
  try {
    const res = await apiRequest(`/api/routines?${params.toString()}`);
    state.coordRoutines = res.items || [];
    renderLiveBannerInto(document.getElementById("live-class-banner"), state.coordRoutines);
    renderCoordTimetable();
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderCoordTimetable() {
  const container = document.getElementById("timetable-results");
  const items = state.coordRoutines;
  if (!items.length) {
    container.innerHTML = `
      <div class="empty-state">
        <strong>No classes match your current filters.</strong>
        <p class="muted-text">Adjust semester, batch, or instructor filters, or click "+ Schedule Class".</p>
      </div>
    `;
    return;
  }

  const today = getTodayContext();
  const useCards = state.viewMode === "cards" || window.innerWidth <= 820;

  if (useCards) {
    container.innerHTML = `
      <div class="cards-list-grid">
        ${items.map((r) => renderRoutineCard(r, today, true, true)).join("")}
      </div>
    `;
  } else {
    const selectedDay = document.getElementById("filter-day").value;
    const daysToShow = selectedDay && selectedDay !== "All" ? [selectedDay] : DAYS_OF_WEEK;
    const colsHtml = daysToShow
      .map((day) => {
        const dayItems = items.filter((r) => r.day_of_week === day);
        const isToday = day === today.dayName;
        return `
          <div class="day-column ${isToday ? "today-col" : ""}">
            <div class="day-col-header">
              <span>${escapeHtml(day)}</span>
              <span class="muted-text">${dayItems.length} ${dayItems.length === 1 ? "class" : "classes"}</span>
            </div>
            <div class="day-col-body">
              ${
                dayItems.length
                  ? dayItems.map((r) => renderRoutineCard(r, today, false, true)).join("")
                  : `<p class="muted-text" style="text-align:center;padding:1rem 0;">No classes scheduled</p>`
              }
            </div>
          </div>
        `;
      })
      .join("");

    container.innerHTML = `<div class="weekly-grid" style="${
      daysToShow.length === 1 ? "grid-template-columns: minmax(280px, 540px);" : ""
    }">${colsHtml}</div>`;
  }

  bindHistoryButtons(container);
  bindCoordCardActions(container);
}

function renderLiveBannerInto(bannerEl, items) {
  const today = getTodayContext();
  const live = [];
  const upcoming = [];

  for (const r of items) {
    const timing = classifyTimingState(r, today);
    if (timing === "LIVE") live.push(r);
    else if (timing === "UPCOMING") upcoming.push(r);
  }

  if (!live.length && !upcoming.length) {
    bannerEl.classList.add("hidden");
    bannerEl.innerHTML = "";
    return;
  }

  const target = live[0] || upcoming[0];
  const isLive = live.length > 0;
  const pill = isLive ? `<span class="live-pill">LIVE NOW</span>` : `<span class="live-pill upcoming-pill">UPCOMING</span>`;
  const joinBtn = isSafeHttpUrl(target.room_or_meeting_link)
    ? `<a href="${escapeHtml(target.room_or_meeting_link)}" target="_blank" rel="noopener noreferrer" class="btn btn-sm">${escapeHtml(
        detectPlatformLabel(target.room_or_meeting_link)
      )}</a>`
    : `<span class="room-chip">${escapeHtml(target.room_or_meeting_link)}</span>`;

  bannerEl.innerHTML = `
    <div class="live-banner-info">
      ${pill}
      <div>
        <strong>${escapeHtml(target.course_code)} — ${escapeHtml(target.course_name)}</strong>
        <div style="font-size:0.82rem;opacity:0.92;">
          ${escapeHtml(formatSemester(target.semester))} &bull; ${escapeHtml(target.batch_section)} &bull; ${escapeHtml(
    target.instructor_name
  )} &bull; ${escapeHtml(target.start_time)}–${escapeHtml(target.end_time)}
        </div>
      </div>
    </div>
    <div>${joinBtn}</div>
  `;
  bannerEl.classList.remove("hidden");
}

function renderRoutineCard(r, today, showDayInHeader, showCoordControls) {
  const timing = classifyTimingState(r, today);
  const isLive = timing === "LIVE";
  const isUpcoming = timing === "UPCOMING";
  const isCancelled = r.status === "Cancelled";
  const isDraft = r.is_published === 0;

  const linkEl =
    !isCancelled && isSafeHttpUrl(r.room_or_meeting_link)
      ? `<a class="join-link" href="${escapeHtml(r.room_or_meeting_link)}" target="_blank" rel="noopener noreferrer">${escapeHtml(
          detectPlatformLabel(r.room_or_meeting_link)
        )}</a>`
      : `<span class="room-chip">${escapeHtml(r.room_or_meeting_link)}</span>`;

  const adminButtons = showCoordControls
    ? `
      <button type="button" class="btn btn-outline btn-xs act-edit" data-id="${r.id}">Edit</button>
      <button type="button" class="btn btn-outline btn-xs act-reschedule" data-id="${r.id}">Reschedule</button>
      ${!isCancelled ? `<button type="button" class="btn btn-outline btn-xs act-cancel" data-id="${r.id}">Cancel</button>` : ""}
      <button type="button" class="btn btn-outline btn-xs act-publish" data-id="${r.id}">${isDraft ? "Publish" : "Unpublish"}</button>
      <button type="button" class="btn btn-outline btn-xs act-delete" data-id="${r.id}">Delete</button>
    `
    : "";

  return `
    <article class="routine-card ${cardBorderClass(r.status)} ${isDraft ? "is-draft" : ""} ${isLive ? "is-live-card" : ""}">
      <div class="card-top">
        <span class="card-time">
          ${showDayInHeader ? `${escapeHtml(r.day_of_week)} &bull; ` : ""}${escapeHtml(r.start_time)} – ${escapeHtml(r.end_time)}
        </span>
        <div style="display:flex;gap:0.25rem;flex-wrap:wrap;">
          ${isLive ? `<span class="live-pill">LIVE</span>` : ""}
          ${isUpcoming ? `<span class="live-pill upcoming-pill">SOON</span>` : ""}
          ${isDraft ? `<span class="draft-badge">Draft</span>` : ""}
          <span class="status-badge ${statusBadgeClass(r.status)}">${escapeHtml(r.status)}</span>
        </div>
      </div>

      <div class="card-course ${isCancelled ? "cancelled-text" : ""}">
        ${escapeHtml(r.course_code)} &bull; ${escapeHtml(r.course_name)}
      </div>

      <div class="card-meta">
        <span><strong>${escapeHtml(formatSemester(r.semester))}</strong> &bull; <strong>Batch:</strong> ${escapeHtml(
    r.batch_section
  )} &bull; ${escapeHtml(r.delivery_mode)}</span>
        <span><strong>Instructor:</strong> ${escapeHtml(r.instructor_name)}</span>
        ${r.specific_date ? `<span><strong>Date:</strong> ${escapeHtml(r.specific_date)}</span>` : ""}
      </div>

      ${r.notes ? `<div class="card-notes">${escapeHtml(r.notes)}</div>` : ""}

      <div class="card-actions">
        ${linkEl}
        <button type="button" class="link-btn act-history" data-id="${r.id}">History</button>
        ${adminButtons}
      </div>
    </article>
  `;
}

function bindHistoryButtons(container) {
  container.querySelectorAll(".act-history").forEach((btn) => {
    btn.addEventListener("click", () => openHistoryModal(Number(btn.dataset.id)));
  });
}

function bindCoordCardActions(container) {
  container.querySelectorAll(".act-edit").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = state.coordRoutines.find((r) => r.id === Number(btn.dataset.id));
      if (item) openRoutineModal("edit", item);
    });
  });

  container.querySelectorAll(".act-reschedule").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = state.coordRoutines.find((r) => r.id === Number(btn.dataset.id));
      if (item) openRescheduleModal(item);
    });
  });

  container.querySelectorAll(".act-cancel").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const item = state.coordRoutines.find((r) => r.id === Number(btn.dataset.id));
      if (!item) return;
      const res = await showConfirmDialog({
        title: `Cancel ${item.course_code} (${formatSemester(item.semester)} • ${item.batch_section})`,
        message: `Cancel ${item.course_name} on ${item.day_of_week} (${item.start_time}–${item.end_time})?`,
        confirmLabel: "Cancel Class",
        confirmClass: "btn-danger",
        requireReason: true,
        reasonPlaceholder: "Reason for cancellation...",
      });
      if (!res.confirmed) return;
      try {
        await apiRequest(`/api/routines/${item.id}/cancel`, { method: "POST", body: { reason: res.reason } });
        showToast("Class cancelled and notification dispatched.", "warning");
        await Promise.all([loadCoordRoutines(), refreshNotificationBadge()]);
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });

  container.querySelectorAll(".act-publish").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const item = state.coordRoutines.find((r) => r.id === Number(btn.dataset.id));
      if (!item) return;
      const targetPublish = item.is_published === 0;
      const res = await showConfirmDialog({
        title: targetPublish ? "Publish Routine Entry" : "Move Routine to Draft",
        message: targetPublish
          ? `Publish ${item.course_code} (${formatSemester(item.semester)} • ${item.batch_section}) to Teachers and Students?`
          : `Unpublish ${item.course_code} (${item.batch_section})?`,
        confirmLabel: targetPublish ? "Publish Now" : "Move to Draft",
        confirmClass: targetPublish ? "btn-success" : "btn-danger",
      });
      if (!res.confirmed) return;
      try {
        await apiRequest(`/api/routines/${item.id}/publish`, {
          method: "POST",
          body: { is_published: targetPublish },
        });
        showToast(targetPublish ? "Routine published." : "Routine moved to draft.", "success");
        await Promise.all([loadCoordRoutines(), refreshNotificationBadge()]);
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });

  container.querySelectorAll(".act-delete").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const item = state.coordRoutines.find((r) => r.id === Number(btn.dataset.id));
      if (!item) return;
      const res = await showConfirmDialog({
        title: "Delete Class Entry",
        message: `Remove ${item.course_code} (${formatSemester(item.semester)} • ${item.batch_section} on ${item.day_of_week})?`,
        confirmLabel: "Delete Class",
        confirmClass: "btn-danger",
      });
      if (!res.confirmed) return;
      try {
        await apiRequest(`/api/routines/${item.id}`, { method: "DELETE" });
        showToast("Class entry deleted.", "info");
        await loadCoordRoutines();
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });
}

// ---------------- Coordinator Portal: Batches & Instructors Management ----------------
async function loadBatchesManagement() {
  const container = document.getElementById("batches-manage-list");
  try {
    const res = await apiRequest("/api/batches");
    const items = res.items || [];
    container.innerHTML = items.length
      ? `
      <table class="data-table">
        <thead><tr><th>Batch</th><th>Department</th><th>Students</th><th>Routines</th><th>Action</th></tr></thead>
        <tbody>
          ${items
            .map(
              (b) => `
            <tr>
              <td><strong>${escapeHtml(b.name)}</strong></td>
              <td>${escapeHtml(b.department)}</td>
              <td>${b.student_count}</td>
              <td>${b.routine_count}</td>
              <td>
                <button type="button" class="btn btn-danger btn-xs act-delete-batch" data-id="${b.id}" data-name="${escapeHtml(
                b.name
              )}" data-count="${b.routine_count}">Delete</button>
              </td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>`
      : `<p class="muted-text">No batches available. Add a batch on the left.</p>`;

    container.querySelectorAll(".act-delete-batch").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const name = btn.dataset.name;
        const count = Number(btn.dataset.count || 0);
        const confirmRes = await showConfirmDialog({
          title: `Delete Batch ${name}`,
          message: `Delete batch '${name}'? ${count} scheduled routine(s) associated with this batch will also be removed cleanly.`,
          confirmLabel: "Delete Batch",
          confirmClass: "btn-danger",
        });
        if (!confirmRes.confirmed) return;
        try {
          await apiRequest(`/api/batches/${btn.dataset.id}`, { method: "DELETE" });
          showToast(`Batch '${name}' deleted.`, "info");
          await Promise.all([loadCatalog(), loadBatchesManagement()]);
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function handleAddBatchSubmit(e) {
  e.preventDefault();
  const errEl = document.getElementById("batch-form-error");
  errEl.classList.add("hidden");

  const name = document.getElementById("bf-name").value.trim();
  const department = document.getElementById("bf-dept").value.trim();
  const studentCount = Number(document.getElementById("bf-count").value);

  if (name.length < 2 || department.length < 2) {
    showInlineError(errEl, "Batch name and department are required.");
    return;
  }

  try {
    const res = await apiRequest("/api/batches", {
      method: "POST",
      body: { name, department, student_count: studentCount || 60 },
    });
    document.getElementById("add-batch-form").reset();
    document.getElementById("bf-count").value = "60";
    showToast(res.message, "success");
    await Promise.all([loadCatalog(), loadBatchesManagement()]);
  } catch (err) {
    showInlineError(errEl, err.message);
  }
}

async function loadInstructorsManagement() {
  const container = document.getElementById("instructors-manage-list");
  try {
    const res = await apiRequest("/api/instructors");
    const items = res.items || [];
    container.innerHTML = items.length
      ? `
      <table class="data-table">
        <thead><tr><th>Instructor</th><th>Department</th><th>Designation</th><th>Routines</th><th>Action</th></tr></thead>
        <tbody>
          ${items
            .map(
              (i) => `
            <tr>
              <td><strong>${escapeHtml(i.full_name)}</strong>${
                i.email ? `<div class="muted-text">${escapeHtml(i.email)}</div>` : ""
              }</td>
              <td>${escapeHtml(i.department)}</td>
              <td>${escapeHtml(i.designation)}</td>
              <td>${i.routine_count}</td>
              <td>
                <button type="button" class="btn btn-danger btn-xs act-delete-inst" data-id="${i.id}" data-name="${escapeHtml(
                i.full_name
              )}" data-count="${i.routine_count}">Delete</button>
              </td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>`
      : `<p class="muted-text">No instructors available. Add one on the left.</p>`;

    container.querySelectorAll(".act-delete-inst").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const name = btn.dataset.name;
        const count = Number(btn.dataset.count || 0);
        const confirmRes = await showConfirmDialog({
          title: `Delete Instructor`,
          message: `Remove '${name}'? ${count} scheduled routine(s) assigned to this instructor will also be removed cleanly.`,
          confirmLabel: "Delete Instructor",
          confirmClass: "btn-danger",
        });
        if (!confirmRes.confirmed) return;
        try {
          await apiRequest(`/api/instructors/${btn.dataset.id}`, { method: "DELETE" });
          showToast(`Instructor '${name}' deleted.`, "info");
          await Promise.all([loadCatalog(), loadInstructorsManagement()]);
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function handleAddInstructorSubmit(e) {
  e.preventDefault();
  const errEl = document.getElementById("inst-form-error");
  errEl.classList.add("hidden");

  const fullName = document.getElementById("if-name").value.trim();
  const department = document.getElementById("if-dept").value.trim();
  const designation = document.getElementById("if-desig").value.trim();
  const email = document.getElementById("if-email").value.trim();

  if (fullName.length < 3 || department.length < 2) {
    showInlineError(errEl, "Instructor name (min 3 chars) and department are required.");
    return;
  }

  try {
    const res = await apiRequest("/api/instructors", {
      method: "POST",
      body: {
        full_name: fullName,
        department,
        designation: designation || "Assistant Professor",
        email: email || null,
      },
    });
    document.getElementById("add-instructor-form").reset();
    document.getElementById("if-desig").value = "Assistant Professor";
    showToast(res.message, "success");
    await Promise.all([loadCatalog(), loadInstructorsManagement()]);
  } catch (err) {
    showInlineError(errEl, err.message);
  }
}

// ---------------- Create / Edit / Extra Class Modal ----------------
function openRoutineModal(mode, item = null) {
  const errEl = document.getElementById("rf-error");
  const conflictEl = document.getElementById("rf-conflict-box");
  errEl.classList.add("hidden");
  conflictEl.classList.add("hidden");

  const titleEl = document.getElementById("routine-modal-title");
  document.getElementById("rf-id").value = item ? String(item.id) : "";

  if (mode === "edit" && item) {
    titleEl.textContent = `Edit Class — ${item.course_code} (${formatSemester(item.semester)} • ${item.batch_section})`;
    document.getElementById("rf-semester").value = String(item.semester);
    populateCourseDropdownForSemester(item.semester, item.course_id);
    document.getElementById("rf-instructor").value = String(item.instructor_id);
    document.getElementById("rf-batch").value = String(item.batch_id);
    document.getElementById("rf-status").value = item.status;
    document.getElementById("rf-day").value = item.day_of_week;
    document.getElementById("rf-date").value = item.specific_date || "";
    document.getElementById("rf-start").value = item.start_time;
    document.getElementById("rf-end").value = item.end_time;
    document.getElementById("rf-mode").value = item.delivery_mode;
    document.getElementById("rf-link").value = item.room_or_meeting_link;
    document.getElementById("rf-notes").value = item.notes || "";
    document.getElementById("rf-published").checked = item.is_published === 1;
    document.getElementById("rf-slot-preset").value = "";
  } else {
    const activeSem = Number(document.getElementById("filter-semester").value) || state.user?.semester || 1;
    const isExtra = mode === "extra";
    titleEl.textContent = isExtra ? "Schedule Extra / Make-up Class" : "Schedule New Class";
    document.getElementById("rf-semester").value = String(activeSem);
    populateCourseDropdownForSemester(activeSem);
    document.getElementById("rf-status").value = isExtra ? "Extra Class" : "Scheduled";
    document.getElementById("rf-day").value = "Saturday";
    document.getElementById("rf-date").value = "";
    document.getElementById("rf-start").value = "15:00";
    document.getElementById("rf-end").value = "16:00";
    document.getElementById("rf-mode").value = "Online";
    document.getElementById("rf-link").value = "https://meet.google.com/classflow-live";
    document.getElementById("rf-notes").value = isExtra ? "Make-up / doubt clearing session" : "";
    document.getElementById("rf-published").checked = true;
    document.getElementById("rf-slot-preset").value = "15:00-16:00";
  }

  openModal("routine-modal");
  previewRoutineConflicts();
}

function syncDayFromDateInput(dateStr, daySelectId) {
  if (!dateStr) return;
  const parts = dateStr.split("-").map(Number);
  if (parts.length !== 3) return;
  const dt = new Date(parts[0], parts[1] - 1, parts[2]);
  const names = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  const dayName = names[dt.getDay()];
  if (DAYS_OF_WEEK.includes(dayName)) {
    document.getElementById(daySelectId).value = dayName;
  }
}

async function previewRoutineConflicts() {
  const conflictEl = document.getElementById("rf-conflict-box");
  const statusVal = document.getElementById("rf-status").value;
  if (statusVal === "Cancelled") {
    conflictEl.classList.add("hidden");
    return;
  }
  const start = document.getElementById("rf-start").value;
  const end = document.getElementById("rf-end").value;
  if (!start || !end || start >= end) {
    conflictEl.classList.add("hidden");
    return;
  }
  try {
    const res = await apiRequest("/api/routines/check-conflicts", {
      method: "POST",
      body: {
        semester: Number(document.getElementById("rf-semester").value),
        instructor_id: Number(document.getElementById("rf-instructor").value),
        batch_id: Number(document.getElementById("rf-batch").value),
        day_of_week: document.getElementById("rf-day").value,
        specific_date: document.getElementById("rf-date").value || null,
        start_time: start,
        end_time: end,
        exclude_routine_id: document.getElementById("rf-id").value ? Number(document.getElementById("rf-id").value) : null,
      },
    });
    if (res.has_conflicts) {
      conflictEl.innerHTML = `<strong>Schedule Clash Detected:</strong> ${res.conflicts
        .map((c) => escapeHtml(c.message))
        .join("<br/>")}`;
      conflictEl.classList.remove("hidden");
    } else {
      conflictEl.classList.add("hidden");
    }
  } catch {
    conflictEl.classList.add("hidden");
  }
}

async function handleRoutineSubmit(e) {
  e.preventDefault();
  const errEl = document.getElementById("rf-error");
  errEl.classList.add("hidden");

  const start = document.getElementById("rf-start").value;
  const end = document.getElementById("rf-end").value;
  const mode = document.getElementById("rf-mode").value;
  const link = document.getElementById("rf-link").value.trim();

  if (!start || !end || end <= start) {
    showInlineError(errEl, "End time must be strictly after start time.");
    return;
  }
  if (!link) {
    showInlineError(errEl, "Please provide a valid meeting link or physical room.");
    return;
  }
  if (mode === "Online" && !isSafeHttpUrl(link)) {
    showInlineError(errEl, "Online classes require a valid meeting URL starting with http:// or https://.");
    return;
  }

  const idVal = document.getElementById("rf-id").value;
  const isPublished = document.getElementById("rf-published").checked;

  if (isPublished && !idVal) {
    const confirmPub = await showConfirmDialog({
      title: "Confirm Schedule & Publish",
      message: "Save and publish this class immediately to Teacher and Student Portals?",
      confirmLabel: "Save & Publish",
      confirmClass: "btn-primary",
    });
    if (!confirmPub.confirmed) return;
  }

  const payload = {
    semester: Number(document.getElementById("rf-semester").value),
    course_id: Number(document.getElementById("rf-course").value),
    instructor_id: Number(document.getElementById("rf-instructor").value),
    batch_id: Number(document.getElementById("rf-batch").value),
    day_of_week: document.getElementById("rf-day").value,
    specific_date: document.getElementById("rf-date").value || null,
    start_time: start,
    end_time: end,
    delivery_mode: mode,
    room_or_meeting_link: link,
    status: document.getElementById("rf-status").value,
    is_published: isPublished,
    notes: document.getElementById("rf-notes").value.trim(),
  };

  try {
    if (idVal) {
      await apiRequest(`/api/routines/${idVal}`, { method: "PUT", body: payload });
      showToast("Routine updated successfully.", "success");
    } else {
      await apiRequest("/api/routines", { method: "POST", body: payload });
      showToast(isPublished ? "Class scheduled and published." : "Routine saved as draft.", "success");
    }
    closeModal("routine-modal");
    await Promise.all([loadCoordRoutines(), refreshNotificationBadge()]);
  } catch (err) {
    showInlineError(errEl, err.message);
    showToast(err.message, "error");
  }
}

// ---------------- Reschedule Modal ----------------
function openRescheduleModal(item) {
  document.getElementById("rs-id").value = String(item.id);
  document.getElementById("rs-summary").innerHTML = `
    <strong>${escapeHtml(item.course_code)} — ${escapeHtml(item.course_name)}</strong><br/>
    ${escapeHtml(formatSemester(item.semester))} &bull; Batch: ${escapeHtml(item.batch_section)} &bull; Instructor: ${escapeHtml(
    item.instructor_name
  )}<br/>
    Current Slot: ${escapeHtml(item.day_of_week)} ${escapeHtml(item.start_time)}–${escapeHtml(item.end_time)}
  `;
  document.getElementById("rs-day").value = item.day_of_week;
  document.getElementById("rs-date").value = item.specific_date || "";
  document.getElementById("rs-start").value = item.start_time;
  document.getElementById("rs-end").value = item.end_time;
  document.getElementById("rs-mode").value = item.delivery_mode;
  document.getElementById("rs-link").value = item.room_or_meeting_link;
  document.getElementById("rs-reason").value = "";
  document.getElementById("rs-error").classList.add("hidden");
  document.getElementById("rs-conflict-box").classList.add("hidden");
  openModal("reschedule-modal");
}

async function previewRescheduleConflicts() {
  const conflictEl = document.getElementById("rs-conflict-box");
  const idVal = Number(document.getElementById("rs-id").value);
  const item = state.coordRoutines.find((r) => r.id === idVal);
  if (!item) return;
  const start = document.getElementById("rs-start").value;
  const end = document.getElementById("rs-end").value;
  if (!start || !end || end <= start) {
    conflictEl.classList.add("hidden");
    return;
  }
  try {
    const res = await apiRequest("/api/routines/check-conflicts", {
      method: "POST",
      body: {
        semester: item.semester,
        instructor_id: item.instructor_id,
        batch_id: item.batch_id,
        day_of_week: document.getElementById("rs-day").value,
        specific_date: document.getElementById("rs-date").value || null,
        start_time: start,
        end_time: end,
        exclude_routine_id: item.id,
      },
    });
    if (res.has_conflicts) {
      conflictEl.innerHTML = `<strong>Clash Warning:</strong> ${res.conflicts.map((c) => escapeHtml(c.message)).join("<br/>")}`;
      conflictEl.classList.remove("hidden");
    } else {
      conflictEl.classList.add("hidden");
    }
  } catch {
    conflictEl.classList.add("hidden");
  }
}

async function handleRescheduleSubmit(e) {
  e.preventDefault();
  const errEl = document.getElementById("rs-error");
  errEl.classList.add("hidden");
  const idVal = document.getElementById("rs-id").value;
  const reason = document.getElementById("rs-reason").value.trim();
  const start = document.getElementById("rs-start").value;
  const end = document.getElementById("rs-end").value;

  if (end <= start) {
    showInlineError(errEl, "New end time must be strictly after new start time.");
    return;
  }
  if (reason.length < 3) {
    showInlineError(errEl, "Please provide a reason for rescheduling.");
    return;
  }

  try {
    await apiRequest(`/api/routines/${idVal}/reschedule`, {
      method: "POST",
      body: {
        day_of_week: document.getElementById("rs-day").value,
        specific_date: document.getElementById("rs-date").value || null,
        start_time: start,
        end_time: end,
        delivery_mode: document.getElementById("rs-mode").value,
        room_or_meeting_link: document.getElementById("rs-link").value.trim(),
        reason,
      },
    });
    closeModal("reschedule-modal");
    showToast("Class rescheduled and alert sent.", "warning");
    await Promise.all([loadCoordRoutines(), refreshNotificationBadge()]);
  } catch (err) {
    showInlineError(errEl, err.message);
  }
}

// ---------------- History Modal ----------------
async function openHistoryModal(routineId) {
  const body = document.getElementById("history-body");
  body.innerHTML = `<p class="muted-text">Loading revision history...</p>`;
  openModal("history-modal");
  try {
    const res = await apiRequest(`/api/routines/${routineId}/history`);
    if (!res.items.length) {
      body.innerHTML = `<p class="muted-text">No revision entries recorded for this class yet.</p>`;
      return;
    }
    body.innerHTML = res.items
      .map(
        (h) => `
      <div class="history-item">
        <div><strong>${escapeHtml(h.action)}</strong> &bull; ${escapeHtml(h.changed_by_name)}</div>
        <div class="muted-text">${escapeHtml(h.created_at)} UTC</div>
        ${h.reason ? `<div style="margin-top:0.25rem;">${escapeHtml(h.reason)}</div>` : ""}
      </div>
    `
      )
      .join("");
  } catch (err) {
    body.innerHTML = `<div class="alert-banner alert-error">${escapeHtml(err.message)}</div>`;
  }
}

// ---------------- Notifications ----------------
async function refreshNotificationBadge() {
  try {
    const res = await apiRequest("/api/notifications");
    const count = res.unread_count || 0;
    els.navUnreadBadge.textContent = String(count);
    els.navUnreadBadge.classList.toggle("hidden", count === 0);
  } catch {
    // non-fatal
  }
}

async function loadNotifications() {
  const unreadOnly = document.getElementById("notif-unread-only").checked;
  const sem = document.getElementById("notif-semester-filter").value;
  const category = document.getElementById("notif-category-filter").value;
  const params = new URLSearchParams();
  if (unreadOnly) params.set("unread_only", "true");
  if (sem) params.set("semester", sem);
  if (category) params.set("category", category);

  try {
    const res = await apiRequest(`/api/notifications?${params.toString()}`);
    els.navUnreadBadge.textContent = String(res.unread_count || 0);
    els.navUnreadBadge.classList.toggle("hidden", (res.unread_count || 0) === 0);
    document.getElementById("notif-summary-text").textContent = `${res.unread_count} unread alert(s)`;

    const container = document.getElementById("notifications-list");
    if (!res.items.length) {
      container.innerHTML = `<div class="empty-state"><strong>No notifications to display.</strong></div>`;
      return;
    }

    container.innerHTML = res.items
      .map(
        (n) => `
      <div class="notif-card ${n.is_read ? "" : "unread"} cat-${escapeHtml(n.category)}">
        <div>
          <div class="notif-title">${escapeHtml(n.title)}</div>
          <div>${escapeHtml(n.message)}</div>
          <div class="notif-meta">
            <span>Type: <strong>${escapeHtml(n.category.replace("_", " "))}</strong></span>
            ${n.semester ? `<span><strong>${escapeHtml(formatSemester(n.semester))}</strong></span>` : ""}
            ${n.target_batch ? `<span>Batch: <strong>${escapeHtml(n.target_batch)}</strong></span>` : ""}
            <span>By: ${escapeHtml(n.created_by_name || "ClassFlow")}</span>
            <span>${escapeHtml(n.created_at)} UTC</span>
          </div>
        </div>
        <div>
          ${
            n.is_read
              ? `<span class="muted-text">Read</span>`
              : `<button type="button" class="btn btn-outline btn-xs act-read-notif" data-id="${n.id}">Mark Read</button>`
          }
        </div>
      </div>
    `
      )
      .join("");

    container.querySelectorAll(".act-read-notif").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await apiRequest(`/api/notifications/${btn.dataset.id}/read`, { method: "POST" });
          await loadNotifications();
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ---------------- Reports & Analytics ----------------
async function loadReports() {
  const sem = document.getElementById("report-semester-filter").value;
  const batch = document.getElementById("report-batch-filter").value;
  const params = new URLSearchParams();
  if (sem) params.set("semester", sem);
  if (batch && batch !== "All") params.set("batch_section", batch);

  try {
    const [summary, changes] = await Promise.all([
      apiRequest(`/api/reports/summary?${params.toString()}`),
      apiRequest("/api/reports/changes?limit=40"),
    ]);

    const t = summary.totals;
    document.getElementById("kpi-grid").innerHTML = `
      <div class="kpi-card"><div class="kpi-label">Total Classes</div><div class="kpi-value">${t.total}</div></div>
      <div class="kpi-card"><div class="kpi-label">Published / Draft</div><div class="kpi-value">${t.published} / ${t.drafts}</div></div>
      <div class="kpi-card"><div class="kpi-label">Rescheduled</div><div class="kpi-value">${t.rescheduled}</div></div>
      <div class="kpi-card"><div class="kpi-label">Cancelled</div><div class="kpi-value">${t.cancelled}</div></div>
      <div class="kpi-card"><div class="kpi-label">Extra Classes</div><div class="kpi-value">${t.extra_classes}</div></div>
      <div class="kpi-card"><div class="kpi-label">Active Clashes</div><div class="kpi-value" style="color:${
        t.active_conflicts === 0 ? "var(--success)" : "var(--danger)"
      };">${t.active_conflicts}</div></div>
    `;

    document.getElementById("section-summary-table").innerHTML = summary.section_summary.length
      ? `
      <table class="data-table">
        <thead><tr><th>Section</th><th>Scheduled</th><th>Rescheduled</th><th>Cancelled</th><th>Extra</th><th>Total</th></tr></thead>
        <tbody>
          ${summary.section_summary
            .map(
              (s) =>
                `<tr><td><strong>${escapeHtml(s.batch_section)}</strong></td><td>${s.scheduled}</td><td>${s.rescheduled}</td><td>${s.cancelled}</td><td>${s.extra}</td><td><strong>${s.total}</strong></td></tr>`
            )
            .join("")}
        </tbody>
      </table>`
      : `<p class="muted-text">No section data available.</p>`;

    document.getElementById("instructor-workload-table").innerHTML = summary.instructor_workload.length
      ? `
      <table class="data-table">
        <thead><tr><th>Instructor</th><th>Active Classes</th><th>Cancelled</th><th>Weekly Hours</th></tr></thead>
        <tbody>
          ${summary.instructor_workload
            .map(
              (i) =>
                `<tr><td><strong>${escapeHtml(i.instructor_name)}</strong></td><td>${i.active_classes}</td><td>${i.cancelled}</td><td>${i.total_hours} hrs</td></tr>`
            )
            .join("")}
        </tbody>
      </table>`
      : `<p class="muted-text">No workload data available.</p>`;

    document.getElementById("unscheduled-slots-box").innerHTML = summary.unscheduled_slots
      .map(
        (u) => `
      <div style="margin-bottom:0.7rem;">
        <strong>${escapeHtml(u.batch_section)} (${escapeHtml(formatSemester(u.semester))})</strong> — <span class="muted-text">${
          u.free_slot_count
        } open slots (Mon–Fri)</span>
        <div style="margin-top:0.25rem;">
          ${u.sample_free_slots
            .map((fs) => `<span class="slot-pill">${escapeHtml(fs.day_of_week.slice(0, 3))} ${escapeHtml(fs.slot)}</span>`)
            .join("")}
        </div>
      </div>
    `
      )
      .join("");

    document.getElementById("conflict-health-box").innerHTML =
      summary.conflicts.length === 0
        ? `<div class="alert-banner" style="background:var(--success-bg);color:var(--success);border-color:#86efac;">
            <strong>All Clear:</strong> Zero overlapping instructor or batch time-slot conflicts detected across Semesters 1–8.
          </div>`
        : summary.conflicts
            .map(
              (c) =>
                `<div class="alert-banner alert-error"><strong>${escapeHtml(c.day_of_week)}:</strong> ${escapeHtml(c.routine_a)} clashes with ${escapeHtml(
                  c.routine_b
                )}</div>`
            )
            .join("");

    document.getElementById("change-log-table").innerHTML = changes.items.length
      ? `
      <table class="data-table">
        <thead><tr><th>Timestamp (UTC)</th><th>Action</th><th>Course / Batch</th><th>Changed By</th><th>Reason / Details</th></tr></thead>
        <tbody>
          ${changes.items
            .map(
              (c) => `
            <tr>
              <td>${escapeHtml(c.created_at)}</td>
              <td><span class="mode-badge">${escapeHtml(c.action)}</span></td>
              <td>${escapeHtml(c.course_code || `#${c.routine_id}`)} ${
                c.batch_section ? `(${escapeHtml(formatSemester(c.semester || 1))} • ${escapeHtml(c.batch_section)})` : ""
              }</td>
              <td>${escapeHtml(c.changed_by_name)}</td>
              <td>${escapeHtml(c.reason || "-")}</td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>`
      : `<p class="muted-text">No schedule changes recorded yet.</p>`;
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ---------------- Audit Logs (Coordinator Only) ----------------
async function loadAuditLogs() {
  const action = document.getElementById("audit-action-filter").value;
  const params = new URLSearchParams();
  if (action && action !== "All") params.set("action", action);

  try {
    const res = await apiRequest(`/api/reports/audit-logs?${params.toString()}`);
    document.getElementById("audit-log-table").innerHTML = res.items.length
      ? `
      <table class="data-table">
        <thead><tr><th>Timestamp (UTC)</th><th>User</th><th>Role</th><th>Event</th><th>Details</th><th>IP</th></tr></thead>
        <tbody>
          ${res.items
            .map(
              (a) => `
            <tr>
              <td>${escapeHtml(a.created_at)}</td>
              <td><strong>${escapeHtml(a.username)}</strong></td>
              <td><span class="role-badge ${roleBadgeClass(a.role)}">${escapeHtml(a.role)}</span></td>
              <td><span class="mode-badge">${escapeHtml(a.action)}</span></td>
              <td>${escapeHtml(a.details)}</td>
              <td>${escapeHtml(a.ip_address)}</td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>`
      : `<p class="muted-text">No audit log entries match the selected filter.</p>`;
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ---------------- Helpers ----------------
function exportCoordCsv() {
  const params = buildCoordFilterParams();
  const sem = document.getElementById("filter-semester").value || "all";
  const batch = document.getElementById("filter-batch").value;
  downloadCsv(`/api/reports/export/csv?${params.toString()}`, `classflow_routine_sem${sem}_${batch || "all"}.csv`)
    .then(() => showToast("Timetable exported to CSV.", "success"))
    .catch((err) => showToast(err.message, "error"));
}

function updatePrintSubtitle(context) {
  if (context === "student" && state.studentProfile) {
    document.getElementById(
      "print-subtitle"
    ).textContent = `Student: ${state.studentProfile.name} | Batch: ${state.studentProfile.batch} | ${formatSemester(
      state.studentProfile.semester
    )}`;
    return;
  }
  const sem =
    context === "teacher"
      ? document.getElementById("tf-semester").value
      : context === "reports"
      ? document.getElementById("report-semester-filter").value
      : document.getElementById("filter-semester").value;
  const semLabel = sem ? formatSemester(sem) : "All Semesters (1st–8th)";
  document.getElementById("print-subtitle").textContent = `ClassFlow Schedule • ${semLabel} • Account: ${
    state.user ? state.user.username : ""
  }`;
}

function showInlineError(el, msg) {
  el.textContent = msg;
  el.classList.remove("hidden");
}
