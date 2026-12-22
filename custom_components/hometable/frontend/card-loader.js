// Home Assistant loads this file on every page, and it only brings in the card.
//
// Before Home Assistant 2026.11 it was loaded at the same time as Home Assistant's
// own app, which puts its own registry of elements in place while it starts. A card
// that was registered before that is unknown to the dashboard, which then says
// "Configuration error" until the page is reloaded. So wait for the app first.
const appIsUp = customElements.whenDefined("home-assistant");
const longEnough = new Promise((resolve) => setTimeout(resolve, 10000));

Promise.race([appIsUp, longEnough])
  .then(() => import("./hometable-card.js"))
  .catch((err) => console.error("Hometable: could not load the dashboard card", err));
