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
