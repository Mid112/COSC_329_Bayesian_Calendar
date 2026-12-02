"use strict";

const $ = (id) => document.getElementById(id);
const form = $("profile-form");
const exams = $("exams");
const mode = $("calendar-mode");
const dialog = $("calendar-dialog");
const storageKey = "bayesian-study-planner-profile-v1";
const actionLabels = {
  rest: "Rest day",
  light: "Light review",
  intense: "Intensive study",
  expired: "Exam already started",
  already_started: "Session already started",
};

let google = { configured: false, connected: false };
let scenarios = null;
let preview = null;
let working = false;
let revision = 0;
let agendaRequest = 0;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function notice(id, message = "", kind = "") {
  const target = $(id);
  target.textContent = message;
  target.className = ["notice", kind].filter(Boolean).join(" ");
  target.hidden = !message;
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Study-Planner": "1" },
    body: JSON.stringify(body),
  };
  try {
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "The request could not be completed.");
    return data;
  } catch (error) {
    if (error instanceof TypeError || error instanceof SyntaxError) {
      throw new Error("The local planner is unavailable. Start it again and retry.");
    }
    throw error;
  }
}

function timezoneLabel() {
  try {
    return new Intl.DateTimeFormat(undefined, {
      timeZone: $("timezone").value, weekday: "short", month: "long", day: "numeric",
    }).format(new Date());
  } catch {
    return "Your workspace";
  }
}

function updateExamControls() {
  const cards = Array.from(exams.children);
  cards.forEach((card, index) => {
    card.querySelector(".exam-heading").textContent = cards.length === 1 ? "Exam" : `Exam ${index + 1}`;
    const remove = card.querySelector(".remove-exam");
    remove.hidden = cards.length === 1;
    remove.setAttribute("aria-label", `Remove exam ${index + 1}`);
  });
  $("add-exam").disabled = cards.length >= 20;
}

function addExam(exam = {}) {
  const card = $("exam-template").content.firstElementChild.cloneNode(true);
  card.dataset.examId = exam.id || crypto.randomUUID();
  const [examDate, examTime] = (exam.exam_at || "").split("T");
  const values = { title: exam.title, exam_date: examDate, exam_time: examTime };
  for (const field of card.querySelectorAll("[data-field]")) {
    field.value = values[field.dataset.field] || "";
  }
  const concepts = card.querySelector(".concepts");
  for (let index = 0; index < 3; index++) {
    const row = $("concept-template").content.firstElementChild.cloneNode(true);
    const concept = exam.concepts?.[index] || {};
    const input = row.querySelector("input");
    const [difficulty, mastery] = row.querySelectorAll("select");
    input.value = concept.name || "";
    input.setAttribute("aria-label", `Concept ${index + 1} name`);
    difficulty.value = concept.difficulty || "easy";
    difficulty.setAttribute("aria-label", `Concept ${index + 1} difficulty`);
    mastery.value = concept.mastery || "";
    mastery.setAttribute("aria-label", `Concept ${index + 1} mastery`);
    concepts.append(row);
  }
  card.querySelector(".remove-exam").addEventListener("click", () => {
    card.remove();
    updateExamControls();
    revise();
    $("add-exam").focus();
  });
  exams.append(card);
  updateExamControls();
  return card;
}

function profileData() {
  return {
    timezone: $("timezone").value.trim(),
    stress: $("stress").value,
    availability: {
      start: $("day-start").value,
      end: $("day-end").value,
      max_study_hours: $("max-hours").valueAsNumber,
    },
    preferences: {
      success_reward: $("success-reward").valueAsNumber,
      hourly_cost: $("hourly-cost").valueAsNumber,
      medium_stress_cost: $("medium-cost").valueAsNumber,
      high_stress_cost: $("high-cost").valueAsNumber,
    },
    exams: Array.from(exams.children, (card) => ({
      id: card.dataset.examId,
      title: card.querySelector('[data-field="title"]').value.trim(),
      exam_at: [
        card.querySelector('[data-field="exam_date"]').value,
        card.querySelector('[data-field="exam_time"]').value,
      ].join("T"),
      concepts: Array.from(card.querySelectorAll(".concept-row"), (row) => {
        const [difficulty, mastery] = row.querySelectorAll("select");
        return {
          name: row.querySelector("input").value.trim(),
          difficulty: difficulty.value,
          mastery: mastery.value || null,
        };
      }),
    })),
  };
}

function saveDraft() {
  try {
    localStorage.setItem(storageKey, JSON.stringify(profileData()));
  } catch {
    // Planning still works when local storage is disabled.
  }
}

function restoreDraft() {
  let draft = {};
  try {
    draft = JSON.parse(localStorage.getItem(storageKey)) || {};
  } catch {
    // An unreadable draft opens a blank form.
  }
  const fields = {
    timezone: draft.timezone ?? Intl.DateTimeFormat().resolvedOptions().timeZone,
    stress: draft.stress,
    "day-start": draft.availability?.start,
    "day-end": draft.availability?.end,
    "max-hours": draft.availability?.max_study_hours,
    "success-reward": draft.preferences?.success_reward,
    "hourly-cost": draft.preferences?.hourly_cost,
    "medium-cost": draft.preferences?.medium_stress_cost,
    "high-cost": draft.preferences?.high_stress_cost,
  };
  Object.entries(fields).forEach(([id, value]) => {
    if (value !== undefined && value !== null) $(id).value = value;
  });
  if (Array.isArray(draft.exams) && draft.exams.length) {
    draft.exams.slice(0, 20).forEach(addExam);
  } else {
    addExam();
  }
  $("today-label").textContent = timezoneLabel();
  if (typeof Intl.supportedValuesOf === "function") {
    $("timezones").append(...Intl.supportedValuesOf("timeZone").map((zone) => {
      const option = element("option");
      option.value = zone;
      return option;
    }));
  }
}

function clearPlan() {
  preview = null;
  $("results").replaceChildren();
  $("result-empty").hidden = false;
  $("apply-plan").hidden = true;
  $("view-practice-calendar").hidden = true;
  notice("result-message");
}

function revise() {
  revision++;
  $("today-label").textContent = timezoneLabel();
  clearPlan();
  notice("form-error");
  saveDraft();
}

function formatTime(value, timezone) {
  return new Intl.DateTimeFormat(undefined, {
    hour: "numeric", minute: "2-digit", timeZone: timezone,
  }).format(new Date(value));
}

function formatDate(value, timezone) {
  return new Intl.DateTimeFormat(undefined, {
    month: "short", day: "numeric", year: "numeric", timeZone: timezone,
  }).format(new Date(value));
}

function renderAgenda(events, timezone) {
  const groups = new Map();
  for (const event of events) {
    const day = formatDate(event.start, timezone);
    if (!groups.has(day)) groups.set(day, element("ul", undefined, "agenda-list"));
    const row = element("li", undefined, "agenda-event");
    const endDate = formatDate(event.end, timezone);
    const endLabel = endDate === day ? "" : `${endDate}, `;
    const time = event.all_day
      ? "All day"
      : `${formatTime(event.start, timezone)} – ${endLabel}${formatTime(event.end, timezone)}`;
    row.append(element("strong", event.title), element("span", time, "agenda-time"));
    groups.get(day).append(row);
  }
  $("practice-events").replaceChildren(...Array.from(groups, ([day, sessions]) => {
    const group = element("section", undefined, "agenda-day");
    group.append(element("h3", day), sessions);
    return group;
  }));
}

async function loadPracticeCalendar() {
  const request = ++agendaRequest;
  let timezone = $("timezone").value.trim();
  try {
    timezone = new Intl.DateTimeFormat(undefined, { timeZone: timezone }).resolvedOptions().timeZone;
  } catch {
    timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  }
  $("practice-timezone").textContent = timezone;
  notice("practice-message", "Loading saved sessions…");
  $("refresh-practice").disabled = true;
  try {
    const { events } = await api(`/api/practice-calendar?timezone=${encodeURIComponent(timezone)}`);
    if (request !== agendaRequest) return;
    renderAgenda(events, timezone);
    notice("practice-message", events.length ? "" : "No sessions yet. Apply a plan to the practice calendar to save one.");
  } catch (error) {
    if (request !== agendaRequest) return;
    $("practice-events").replaceChildren();
    notice("practice-message", error.message, "error");
  } finally {
    if (request === agendaRequest) $("refresh-practice").disabled = false;
  }
}

$("refresh-practice").addEventListener("click", loadPracticeCalendar);

function percentage(value) {
  return new Intl.NumberFormat(undefined, {
    style: "percent", maximumFractionDigits: 1,
  }).format(value);
}

function evaluationTable(item) {
  const wrapper = element("div", undefined, "table-wrap");
  const table = element("table");
  table.setAttribute("aria-label", "Expected utility by action");
  const heading = table.createTHead().insertRow();
  for (const name of ["Action", "Pass", "High stress", "Utility"]) {
    const cell = element("th", name);
    cell.scope = "col";
    heading.append(cell);
  }
  const body = table.createTBody();
  for (const evaluation of item.evaluations) {
    const row = body.insertRow();
    const selected = evaluation.action === item.action;
    if (selected) row.className = "chosen";
    const label = element("th", actionLabels[evaluation.action]);
    label.scope = "row";
    if (selected) label.append(element("small", " · Chosen"));
    if (!evaluation.feasible) {
      const info = element("small", " · Unavailable");
      info.title = evaluation.infeasible_reason;
      label.append(info);
    }
    row.append(label);
    for (const value of [percentage(evaluation.pass_probability),
      percentage(evaluation.high_stress_probability), evaluation.expected_utility.toFixed(2)]) {
      row.insertCell().textContent = value;
    }
  }
  wrapper.append(table);
  return wrapper;
}

function planItem(item, zone, applied = false) {
  const article = element("article", undefined, "plan-item");
  const examDay = formatDate(item.exam_at, zone);
  article.append(element("h3", item.exam_title), element("p", `Exam · ${examDay}`, "subtle"));
  const summary = element("div", undefined, `plan-summary ${item.action === "rest" ? "rest" : ""}`);
  summary.append(element("strong", actionLabels[item.action]));
  if (item.event) {
    const start = formatTime(item.event.start.dateTime, zone);
    const end = formatTime(item.event.end.dateTime, zone);
    summary.append(element("p", `${start} – ${end} · ${zone}`));
  } else if (item.action === "rest") {
    const count = item.replace_event_ids.length;
    const description = count
      ? `${count} upcoming study block${count === 1 ? "" : "s"} ${applied ? "removed" : "to remove"}`
      : "No study block scheduled";
    summary.append(element("p", description));
  }
  article.append(summary);
  if (!applied || item.action !== "rest") article.append(element("p", item.reason, "plan-reason"));
  if (item.evaluations.length) article.append(evaluationTable(item));
  return article;
}

function showPlan(result) {
  const { key, plan, mode: target } = result;
  preview = key ? result : null;
  $("result-empty").hidden = true;
  $("results").replaceChildren(...plan.items.map((item) => planItem(item, plan.timezone, plan.applied)));
  const hasChanges = plan.items.some((item) => item.event || item.replace_event_ids.length);
  $("apply-plan").hidden = !key || !hasChanges;
  $("view-practice-calendar").hidden = !plan.applied || target !== "practice";
  $("apply-plan").textContent = target === "google" ? "Apply to Google Calendar" : "Apply to practice calendar";
  if (plan.applied) {
    const changes = plan.calendar_changes.length;
    notice("result-message",
      `${changes} calendar change${changes === 1 ? "" : "s"} saved to ${target === "google" ? "Google Calendar" : "the practice calendar"}.`,
      "success");
  } else {
    notice("result-message", hasChanges ? "Review the recommendation, then apply it to your calendar." : "Your calendar is up to date for this plan.");
  }
}

function setWorking(value) {
  working = value;
  $("generate").disabled = value;
  $("apply-plan").disabled = value;
  mode.disabled = value;
}

form.addEventListener("input", revise);
form.addEventListener("invalid", (event) => {
  const details = event.target.closest("details");
  if (details) details.open = true;
}, true);
$("add-exam").addEventListener("click", () => {
  const card = addExam();
  revise();
  card.querySelector("input").focus();
});
mode.addEventListener("change", () => {
  revision++;
  clearPlan();
  updateSidebar();
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (working) return;
  clearPlan();
  notice("form-error");
  const startedAt = revision;
  saveDraft();
  setWorking(true);
  $("generate").textContent = "Generating…";
  try {
    const result = await api("/api/preview", { profile: profileData(), mode: mode.value });
    if (startedAt !== revision) return;
    showPlan(result);
    if (matchMedia("(max-width: 960px)").matches) {
      $("plan-title").scrollIntoView({ block: "start" });
    }
  } catch (error) {
    if (startedAt === revision) notice("form-error", error.message, "error");
  } finally {
    setWorking(false);
    $("generate").textContent = "Generate study plan";
  }
});

$("apply-plan").addEventListener("click", async () => {
  if (!preview || working) return;
  const startedAt = revision;
  setWorking(true);
  $("apply-plan").textContent = "Saving…";
  try {
    const result = await api("/api/apply", { key: preview.key });
    if (startedAt === revision) showPlan(result);
    else notice("result-message", "The previous plan was saved. Generate a plan for your latest edits.", "success");
    if (result.mode === "practice" && location.hash === "#practice-calendar") loadPracticeCalendar();
  } catch (error) {
    preview = null;
    $("apply-plan").hidden = true;
    notice("result-message", error.message, "error");
  } finally {
    setWorking(false);
  }
});

function updateSidebar() {
  const selected = mode.value === "google";
  $("connection-dot").classList.toggle("connected", selected);
  $("sidebar-status").textContent = selected ? "Google Calendar" : "Practice calendar";
  $("sidebar-detail").textContent = selected ? "Primary calendar connected" : "Stored on this device";
}

function updateGoogle(state, selectGoogle = false) {
  google = state;
  mode.options[1].disabled = !state.connected;
  if (!state.connected) mode.value = "practice";
  if (state.connected && selectGoogle) mode.value = "google";
  $("calendar-status").textContent = state.connected
    ? "Connected to your primary Google Calendar."
    : state.configured
      ? "Your Google app is ready. Sign in to give the planner access to your calendar."
      : "Connect your Google account to check availability and schedule sessions.";
  $("calendar-setup").hidden = state.configured;
  $("connect-google").hidden = !state.configured || state.connected;
  $("change-google").hidden = !state.configured || state.connected;
  $("disconnect-google").hidden = !state.connected;
  $("calendar-settings").textContent = state.connected ? "Google Calendar · Connected" : "Google Calendar";
  updateSidebar();
}

$("calendar-settings").addEventListener("click", () => {
  notice("calendar-error");
  dialog.showModal();
});
$("close-calendar").addEventListener("click", () => dialog.close());
$("change-google").addEventListener("click", () => {
  $("calendar-setup").hidden = false;
  $("google-file").focus();
});

async function calendarAction(button, work) {
  notice("calendar-error");
  button.disabled = true;
  try {
    await work();
  } catch (error) {
    notice("calendar-error", error.message, "error");
  } finally {
    button.disabled = false;
  }
}

$("upload-google").addEventListener("click", () => calendarAction($("upload-google"), async () => {
  const file = $("google-file").files[0];
  if (!file || file.size > 64000) throw new Error("Choose the downloaded Google Desktop OAuth JSON file.");
  let credentials;
  try {
    credentials = JSON.parse(await file.text());
  } catch {
    throw new Error("This file is not valid JSON. Download the OAuth client file again.");
  }
  updateGoogle(await api("/api/google/configure", { credentials }));
  $("google-file").value = "";
  revise();
  $("connect-google").focus();
}));

$("connect-google").addEventListener("click", () => calendarAction($("connect-google"), async () => {
  saveDraft();
  const { url } = await api("/api/google/connect", {});
  window.location.assign(url);
}));
$("disconnect-google").addEventListener("click", () => calendarAction($("disconnect-google"), async () => {
  updateGoogle(await api("/api/google/disconnect", {}));
  revise();
  $("connect-google").focus();
}));

function showScenario(scenario) {
  const zone = scenario.plan.timezone;
  const result = $("scenario-result");
  const item = scenario.plan.items[0];
  result.replaceChildren(
    element("h2", scenario.name),
    element("p", scenario.description),
    element("p", `Current stress: ${scenario.stress} · ${scenario.days} days until the exam`),
  );
  if (scenario.concepts) {
    const facts = element("ul", undefined, "scenario-facts");
    for (const concept of scenario.concepts) {
      facts.append(element("li", `${concept.name} · ${concept.difficulty} difficulty · ${concept.mastery || "unknown"} mastery`));
    }
    result.append(facts);
  }
  if (scenario.before) {
    const before = scenario.before.items[0];
    const removed = scenario.plan.calendar_changes.some((change) => change.operation === "delete");
    result.append(element("p",
      `Before: ${actionLabels[before.action]}. After: ${actionLabels[item.action]}.${removed ? " The original future study block was removed." : ""}`,
      "notice"));
  }
  result.append(planItem(item, zone, scenario.plan.applied));
  $("scenario-buttons").querySelectorAll("button").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.scenarioId === scenario.id));
  });
}

async function loadScenarios() {
  if (scenarios) return;
  $("scenario-result").textContent = "Running student simulations…";
  try {
    ({ scenarios } = await api("/api/scenarios"));
    const buttons = scenarios.map((scenario) => {
      const button = element("button", undefined, "scenario-button");
      button.type = "button";
      button.dataset.scenarioId = scenario.id;
      button.append(element("span", scenario.name), element("small", actionLabels[scenario.plan.items[0].action]));
      button.addEventListener("click", () => showScenario(scenario));
      return button;
    });
    $("scenario-buttons").replaceChildren(...buttons);
    showScenario(scenarios[0]);
  } catch (error) {
    $("scenario-result").replaceChildren(element("p", error.message, "notice error"));
    const retry = element("button", "Retry", "button secondary");
    retry.addEventListener("click", loadScenarios);
    $("scenario-result").append(retry);
  }
}

function navigate() {
  const selected = location.hash.slice(1);
  const view = ["practice-calendar", "scenarios", "model"].includes(selected) ? selected : "planner";
  document.querySelectorAll(".view").forEach((section) => { section.hidden = section.id !== view; });
  document.querySelectorAll("[data-view]").forEach((button) => {
    if (button.dataset.view === view) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  if (view === "scenarios") loadScenarios();
  if (view === "practice-calendar") loadPracticeCalendar();
  window.scrollTo(0, 0);
}

document.querySelectorAll("[data-view]").forEach((button) => {
  button.addEventListener("click", () => { location.hash = button.dataset.view; });
});
window.addEventListener("hashchange", navigate);

async function initialize() {
  restoreDraft();
  updateGoogle(google);
  navigate();
  const callback = new URLSearchParams(location.search).get("calendar");
  if (callback) history.replaceState(null, "", location.pathname + location.hash);
  try {
    updateGoogle(await api("/api/state"), true);
    if (callback === "connected") {
      notice("global-message", "Google Calendar is connected. Generate a plan to check your availability.", "success");
    } else if (callback) {
      const message = callback === "denied" ? "Google sign-in was canceled." :
        callback === "expired" ? "That sign-in request has expired." : "Google sign-in could not finish.";
      notice("global-message", message + " Open Google Calendar to try again.", "error");
    }
  } catch (error) {
    notice("global-message", error.message, "error");
  }
}

initialize();
