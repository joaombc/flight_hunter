import { readSearch } from "./google/extract";

const read = () => readSearch(location.href, document);
const onFlights = () => location.pathname.startsWith("/travel/flights");

chrome.runtime.onMessage.addListener((message, _sender, reply) => {
  if (message?.type === "read-search") reply(onFlights() ? read() : null);
});

// A shadow root keeps Google's styles and ours apart.
const host = document.createElement("div");
const root = host.attachShadow({ mode: "closed" });
root.innerHTML = `
  <style>
    button {
      position: fixed; right: 24px; bottom: 24px; z-index: 2147483000;
      padding: 12px 18px; border: 0; border-radius: 10px; cursor: pointer;
      background: #0f766e; color: #fff; font: 600 14px/1.2 system-ui, sans-serif;
      box-shadow: 0 4px 16px rgb(0 0 0 / .25);
    }
    button:hover { background: #115e59; }
    button:focus-visible { outline: 3px solid #5eead4; outline-offset: 2px; }
  </style>
  <button type="button">Find Better Flights</button>`;
root.querySelector("button")!.addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "open-dashboard", search: read() });
});
document.documentElement.append(host);

// Google Flights changes pages without reloading, so check the address again now and then.
const update = () => (host.style.display = onFlights() ? "" : "none");
update();
setInterval(update, 1000);
