const API = "http://127.0.0.1:8000/api";

// Opens the dashboard, with the search read from Google Flights when there is one.
function openDashboard(search) {
  const hash = search ? "#" + encodeURIComponent(JSON.stringify(search)) : "";
  chrome.tabs.create({ url: chrome.runtime.getURL("dashboard.html") + hash });
}

chrome.runtime.onMessage.addListener((message) => {
  if (message?.type === "open-dashboard") openDashboard(message.search);
});

chrome.action.onClicked.addListener(async (tab) => {
  let search = null;
  try {
    // Only answers on Google Flights tabs, where the content script runs.
    search = await chrome.tabs.sendMessage(tab.id, { type: "read-search" });
  } catch {
    // Any other page: start with an empty form.
  }
  openDashboard(search);
});

// Price alerts: the backend finds them, this shows them.
async function showAlerts() {
  let alerts;
  try {
    const response = await fetch(`${API}/alerts?only_new=true`);
    if (!response.ok) return;
    alerts = await response.json();
  } catch {
    return; // The backend is not running. The alerts wait there.
  }
  for (const alert of alerts) {
    await chrome.notifications.create(`saved-${alert.saved_id}-${alert.id}`, {
      type: "basic",
      iconUrl: chrome.runtime.getURL("icon128.png"),
      title: { target: "Target price reached", drop: "Price drop", date: "Cheaper on another date", deal: "Flight deal" }[alert.kind],
      message: alert.message,
    });
    await fetch(`${API}/alerts/${alert.id}/notified`, { method: "POST" });
  }
}

chrome.alarms.get("alerts").then((alarm) => alarm ?? chrome.alarms.create("alerts", { delayInMinutes: 0.5, periodInMinutes: 5 }));
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "alerts") return showAlerts();
});

chrome.notifications.onClicked.addListener((id) => {
  openDashboard({ saved: Number(id.split("-")[1]) });
  chrome.notifications.clear(id);
});
