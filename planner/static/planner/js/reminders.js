// Reminders: ask the server every minute which reminders are due,
// then show each one once as an in-app card and (if allowed) a browser notification.
(function () {
  "use strict";

  var box = document.querySelector("[data-reminders-url]");
  if (!box) return;

  var STORAGE_KEY = "unify-shown-reminders";
  var CHECK_EVERY_MS = 60 * 1000;

  // Keys of reminders already shown in this browser.
  function shownKeys() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY)) || [];
    } catch (error) {
      return [];
    }
  }

  function rememberKey(key) {
    // Keep only the last 200 keys so the list never grows forever.
    var keys = shownKeys().concat(key).slice(-200);
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(keys));
    } catch (error) {
      // Storage can be full or blocked; the reminder may then show again.
    }
  }

  // User-written text keeps its own direction beside the English words around it.
  function userText(text) {
    var element = document.createElement("bdi");
    element.textContent = text;
    return element;
  }

  // System notifications take plain text only, so the same isolation is done
  // with the invisible "first strong isolate" characters.
  function isolated(text) {
    return "\u2068" + text + "\u2069";
  }

  // In-app card at the bottom of the page.
  function showCard(reminder) {
    var card = document.createElement("div");
    card.className = "reminder-toast";
    card.setAttribute("role", "status");

    var icon = document.createElement("i");
    icon.className = "fa-regular fa-bell";
    icon.setAttribute("aria-hidden", "true");

    var text = document.createElement("div");
    text.className = "reminder-toast-text";
    var title = document.createElement("strong");
    title.append(reminder.kind + ": ", userText(reminder.name));
    var body = document.createElement("span");
    body.append(reminder.when);
    if (reminder.room) body.append(" · ", userText(reminder.room));
    var link = document.createElement("a");
    link.href = reminder.url;
    link.textContent = "Open";
    text.append(title, body, link);

    var close = document.createElement("button");
    close.type = "button";
    close.className = "reminder-toast-close";
    close.setAttribute("aria-label", "Dismiss reminder");
    close.textContent = "×";
    close.addEventListener("click", function () { card.remove(); });

    card.append(icon, text, close);
    box.append(card);
  }

  // System notification, only if the user allowed it in Settings.
  function showBrowserNotification(reminder) {
    if (!("Notification" in window) || Notification.permission !== "granted") return;
    var notification = new Notification(reminder.kind + ": " + isolated(reminder.name), {
      body: reminder.when + (reminder.room ? " · " + isolated(reminder.room) : ""),
      tag: reminder.key,
    });
    notification.onclick = function () {
      window.focus();
      window.location.href = reminder.url;
    };
  }

  function checkReminders() {
    fetch(box.dataset.remindersUrl, { headers: { "X-Requested-With": "XMLHttpRequest" } })
      .then(function (response) { return response.ok ? response.json() : { reminders: [] }; })
      .then(function (data) {
        var already = shownKeys();
        (data.reminders || []).forEach(function (reminder) {
          if (already.indexOf(reminder.key) !== -1) return;
          rememberKey(reminder.key);
          showCard(reminder);
          showBrowserNotification(reminder);
        });
      })
      .catch(function () {
        // Offline or logged out: try again on the next check.
      });
  }

  // Settings page: button that asks the browser for notification permission.
  function setupPermissionButton() {
    var button = document.querySelector("[data-enable-notifications]");
    var status = document.querySelector("[data-notification-status]");
    if (!button || !status) return;

    function updateStatus() {
      if (!("Notification" in window)) {
        status.textContent = "This browser does not support notifications.";
        button.hidden = true;
      } else if (Notification.permission === "granted") {
        status.textContent = "Browser notifications are on.";
        button.hidden = true;
      } else if (Notification.permission === "denied") {
        status.textContent = "Notifications are blocked. Allow them from the browser's site settings.";
        button.hidden = true;
      } else {
        status.textContent = "Browser notifications are off. Reminders still appear inside Unify.";
        button.hidden = false;
      }
    }

    button.addEventListener("click", function () {
      Notification.requestPermission().then(updateStatus);
    });
    updateStatus();
  }

  setupPermissionButton();
  checkReminders();
  window.setInterval(checkReminders, CHECK_EVERY_MS);
}());
