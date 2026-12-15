"use strict";

const $ = (s) => document.querySelector(s);

const STATUS = {
  green: { label: "Норма", cls: "green" },
  onwork: { label: "На работе", cls: "onwork" },
  red: { label: "Внимание", cls: "red" },
  nodata: { label: "Нет отметок", cls: "nodata" },
};

const STATUS_REFRESH_MS = 60_000;
let currentStatus = null;
let lastQuery = "";
let searchVersion = 0;
let searchPending = false;
let statusPending = false;

function reportVersion(status) {
  if (!status?.has_data) return null;
  return status.revision || JSON.stringify([status.date, status.published_at, status.filename, status.count]);
}

function renderStatus(status) {
  currentStatus = status;
  const line = $("#status-line");
  $("#q").disabled = !status.has_data;
  $("#lookup-form button").disabled = !status.has_data;
  if (!status.has_data) {
    line.textContent = "Данные за сегодня ещё не загружены. Загляните позже.";
    $("#results").replaceChildren();
    return;
  }

  line.replaceChildren();
  if (status.date) {
    const date = document.createElement("time");
    date.dateTime = status.date;
    date.className = "report-date";
    date.textContent = status.date.split("-").reverse().join(".");
    line.append("Данные за ", date, " · ");
  }
  const bits = [];
  if (status.weekday_name) bits.push(status.weekday_name);
  if (status.day_type_label) bits.push(status.day_type_label);
  bits.push(`норма присутствия ${status.required_presence} (обед ${status.lunch} включён)`);
  const earlyCutoff = status.early_arrival_cutoff || status.arrival_window?.split("–")[0];
  if (status.early_required_net && earlyCutoff)
    bits.push(`для прихода до ${earlyCutoff} зачётная норма ${status.early_required_net}`);
  if (status.published_at) bits.push(`загружено ${status.published_at}`);
  line.append(bits.join(" · "));
  if (status.report_is_today === false) line.append(" — отчёт не за сегодняшнюю дату");
}

async function refreshStatus() {
  if (document.hidden || statusPending || searchPending) return;
  statusPending = true;
  const version = searchVersion;
  try {
    const r = await fetch("/api/status");
    if (!r.ok) throw new Error("Не удалось получить статус данных.");
    const status = await r.json();
    if (version !== searchVersion) return;

    const reportChanged = reportVersion(status) !== reportVersion(currentStatus);
    if (reportChanged && status.has_data && lastQuery) {
      await lookup(lastQuery, { background: true });
    } else if (!currentStatus || reportChanged || status.report_is_today !== currentStatus.report_is_today) {
      renderStatus(status);
    }
  } catch {
    if (!currentStatus && version === searchVersion)
      $("#status-line").textContent = "Не удалось получить статус данных.";
  } finally {
    statusPending = false;
  }
}

function showErr(msg) {
  const e = $("#err");
  e.textContent = msg;
  e.hidden = false;
}
function hideErr() {
  $("#err").hidden = true;
}

async function lookup(q, { background = false } = {}) {
  const version = ++searchVersion;
  searchPending = true;
  try {
    const r = await fetch("/api/lookup?q=" + encodeURIComponent(q));
    const body = await r.json();
    if (version !== searchVersion) return;
    if (r.status === 404) {
      renderStatus({ has_data: false });
      return;
    }
    if (!r.ok) throw new Error(body.detail || "Ошибка запроса");
    renderStatus(body.status);
    render(body.matches, body.truncated);
  } catch (e) {
    if (version === searchVersion && !background) {
      $("#results").replaceChildren();
      showErr(e.message);
    }
  } finally {
    if (version === searchVersion) searchPending = false;
  }
}

$("#lookup-form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  hideErr();
  const q = $("#q").value.trim();
  if (q.length < 3) {
    showErr("Введите минимум 3 символа.");
    return;
  }
  lastQuery = q;
  lookup(q);
});

function render(matches, truncated) {
  const wrap = $("#results");
  wrap.innerHTML = "";
  if (!matches.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.style.marginTop = "1rem";
    p.textContent =
      "Ничего не найдено. Проверьте написание фамилии или попробуйте табельный номер.";
    wrap.appendChild(p);
    return;
  }

  if (matches.length > 1) {
    const h = document.createElement("p");
    h.className = "muted";
    h.style.margin = "1rem 0 .25rem";
    h.textContent = `Найдено совпадений: ${matches.length}${truncated ? "+ (показаны первые 30)" : ""}`;
    wrap.appendChild(h);
  }

  const tpl = $("#card-tpl");
  for (const m of matches) {
    const node = tpl.content.firstElementChild.cloneNode(true);
    node.querySelector(".rc-name").textContent = m.name || "—";
    node.querySelector(".rc-tab").textContent = m.tab ? "таб. № " + m.tab : "";

    const st = m.late ? STATUS.red : (
      m.status === "red" ? null : STATUS[m.status] || STATUS.nodata
    );
    const chip = node.querySelector(".chip");
    if (st) {
      chip.textContent = st.label;
      chip.classList.add(st.cls);
    } else {
      chip.hidden = true;
    }

    node.querySelector(".rc-in").textContent = m.t_in || "—";
    node.querySelector(".rc-presence").textContent = m.actual_presence || "—";
    node.querySelector(".rc-norm").textContent = m.required_net || "—";

    const outCell = node.querySelector(".rc-leave");
    const outVal = node.querySelector(".rc-out");
    if (m.can_leave) {
      outVal.textContent = m.can_leave;
      if (m.late) outCell.classList.add("warn-cell");
    } else {
      outVal.textContent = "—";
      outCell.classList.add("dim");
    }

    const reason = node.querySelector(".rc-reason");
    let txt = "";
    if (m.late) {
      txt = (m.reason || "").split(";").find((part) =>
        part.trim().startsWith("Поздний приход")
      )?.trim() || "Зафиксирован поздний приход.";
    } else if (m.status === "green" && m.t_out) {
      txt = `Ушли в ${m.t_out}.`;
    }
    reason.textContent = txt;
    reason.hidden = !txt;

    wrap.appendChild(node);
  }
}

refreshStatus();
setInterval(refreshStatus, STATUS_REFRESH_MS);
document.addEventListener("visibilitychange", refreshStatus);
