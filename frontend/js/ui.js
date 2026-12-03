/**
 * ClassFlow UI helpers: HTML escaping, semester formatting, safe URLs, live class detection, toasts, and modals.
 */

export const DAYS_OF_WEEK = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
export const SEMESTERS = [1, 2, 3, 4, 5, 6, 7, 8];

export function formatSemester(sem) {
  const n = Number(sem);
  if (n === 1) return "1st Sem";
  if (n === 2) return "2nd Sem";
  if (n === 3) return "3rd Sem";
  return `${n}th Sem`;
}

export function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function isSafeHttpUrl(raw) {
  if (!raw || typeof raw !== "string") return false;
  try {
    const u = new URL(raw.trim());
    return u.protocol === "http:" || u.protocol === "https:";
  } catch {
    return false;
  }
}

export function detectPlatformLabel(link) {
  const lower = (link || "").toLowerCase();
  if (lower.includes("meet.google.com")) return "Join Google Meet";
  if (lower.includes("zoom.us")) return "Join Zoom";
  if (lower.includes("teams.microsoft.com") || lower.includes("teams.live.com")) return "Join MS Teams";
  return "Join Online Class";
}

export function statusBadgeClass(status) {
  switch (status) {
    case "Scheduled":
      return "status-scheduled";
    case "Rescheduled":
      return "status-rescheduled";
    case "Cancelled":
      return "status-cancelled";
    case "Extra Class":
      return "status-extra";
    default:
      return "status-scheduled";
  }
}

export function cardBorderClass(status) {
  switch (status) {
    case "Rescheduled":
      return "status-border-rescheduled";
    case "Cancelled":
      return "status-border-cancelled";
    case "Extra Class":
      return "status-border-extra";
    default:
      return "";
  }
}

export function roleBadgeClass(role) {
  if (role === "coordinator") return "role-admin";
  if (role === "teacher") return "role-faculty";
  return "role-student";
}

export function roleDisplayName(role) {
  if (role === "coordinator") return "Coordinator";
  if (role === "teacher") return "Teacher";
  return "Student";
}

export function toMinutes(hhmm) {
  const [h, m] = (hhmm || "00:00").split(":").map(Number);
  return h * 60 + m;
}

export function getTodayContext() {
  const now = new Date();
  const weekdayNames = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  const dayName = weekdayNames[now.getDay()];
  const yyyy = now.getFullYear();
  const mm = String(now.getMonth() + 1).padStart(2, "0");
  const dd = String(now.getDate()).padStart(2, "0");
  return {
    dayName,
    isoDate: `${yyyy}-${mm}-${dd}`,
    nowMinutes: now.getHours() * 60 + now.getMinutes(),
  };
}

export function classifyTimingState(routine, todayCtx = getTodayContext()) {
  if (routine.status === "Cancelled" || routine.is_published === 0) return null;
  if (routine.day_of_week !== todayCtx.dayName) return null;
  if (routine.specific_date && routine.specific_date !== todayCtx.isoDate) return null;

  const startMin = toMinutes(routine.start_time);
  const endMin = toMinutes(routine.end_time);
  if (todayCtx.nowMinutes >= startMin && todayCtx.nowMinutes < endMin) {
    return "LIVE";
  }
  if (startMin > todayCtx.nowMinutes && startMin - todayCtx.nowMinutes <= 90) {
    return "UPCOMING";
  }
  return null;
}

export function showToast(message, type = "info", durationMs = 4200) {
  const container = document.getElementById("toast-container");
  if (!container) return;

  const toast = document.createElement("div");
  toast.className = `toast ${type}`;
  toast.innerHTML = `
    <span>${escapeHtml(message)}</span>
    <button type="button" class="toast-close" aria-label="Dismiss">&times;</button>
  `;
  const remove = () => toast.remove();
  toast.querySelector(".toast-close").addEventListener("click", remove);
  container.appendChild(toast);
  if (durationMs > 0) {
    setTimeout(remove, durationMs);
  }
}

export function openModal(modalId) {
  const el = document.getElementById(modalId);
  if (el) el.classList.remove("hidden");
}

export function closeModal(modalId) {
  const el = document.getElementById(modalId);
  if (el) el.classList.add("hidden");
}

export function showConfirmDialog({
  title,
  message,
  confirmLabel = "Confirm",
  confirmClass = "btn-danger",
  requireReason = false,
  reasonPlaceholder = "Enter reason...",
}) {
  return new Promise((resolve) => {
    const titleEl = document.getElementById("confirm-title");
    const msgEl = document.getElementById("confirm-message");
    const reasonWrap = document.getElementById("confirm-reason-wrap");
    const reasonInput = document.getElementById("confirm-reason-input");
    const errEl = document.getElementById("confirm-error");
    const okBtn = document.getElementById("confirm-ok-btn");

    titleEl.textContent = title;
    msgEl.textContent = message;
    errEl.classList.add("hidden");
    errEl.textContent = "";

    if (requireReason) {
      reasonWrap.classList.remove("hidden");
      reasonInput.value = "";
      reasonInput.placeholder = reasonPlaceholder;
    } else {
      reasonWrap.classList.add("hidden");
    }

    okBtn.textContent = confirmLabel;
    okBtn.className = `btn ${confirmClass}`;

    const modal = document.getElementById("confirm-modal");
    const cleanup = (result) => {
      okBtn.removeEventListener("click", onConfirm);
      modal.querySelectorAll("[data-close-modal='confirm-modal']").forEach((btn) => {
        btn.removeEventListener("click", onCancel);
      });
      closeModal("confirm-modal");
      resolve(result);
    };

    const onConfirm = () => {
      if (requireReason) {
        const reason = reasonInput.value.trim();
        if (reason.length < 3) {
          errEl.textContent = "Please provide a brief reason (at least 3 characters).";
          errEl.classList.remove("hidden");
          return;
        }
        cleanup({ confirmed: true, reason });
      } else {
        cleanup({ confirmed: true, reason: "" });
      }
    };

    const onCancel = () => cleanup({ confirmed: false, reason: "" });

    okBtn.addEventListener("click", onConfirm);
    modal.querySelectorAll("[data-close-modal='confirm-modal']").forEach((btn) => {
      btn.addEventListener("click", onCancel);
    });

    openModal("confirm-modal");
    if (requireReason) reasonInput.focus();
  });
}
