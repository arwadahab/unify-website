(function () {
  "use strict";

  // Keep these thresholds and display units aligned with time_left_label().
  function formatCountdown(due) {
    var seconds = (due.getTime() - Date.now()) / 1000;
    var level = seconds <= 24 * 60 * 60 ? "red" : seconds <= 3 * 24 * 60 * 60 ? "yellow" : "gray";
    var text;
    if (seconds <= 0) {
      if (-seconds <= 60 * 60) return { text: "Due now", level: "red" };
      seconds = -seconds;
      text = "Overdue by ";
    } else {
      text = "";
    }
    var minutes = Math.floor(seconds / 60);
    if (minutes >= 24 * 60) text += Math.floor(minutes / (24 * 60)) + "d " + Math.floor((minutes % (24 * 60)) / 60) + "h";
    else if (minutes >= 60) text += Math.floor(minutes / 60) + "h " + (minutes % 60) + "m";
    else text += minutes + "m";
    return { text: text + (text.indexOf("Overdue") === 0 ? "" : " left"), level: level };
  }

  function updateCountdowns() {
    document.querySelectorAll("[data-due]").forEach(function (element) {
      var result = formatCountdown(new Date(element.dataset.due));
      element.classList.remove("red", "yellow", "gray");
      element.classList.add(result.level);
      var icon = element.querySelector("i");
      var label = icon ? icon.outerHTML : "";
      element.innerHTML = label + result.text;
      element.setAttribute("aria-label", result.text);
    });
  }

  updateCountdowns();
  window.setInterval(updateCountdowns, 30000);
  document.addEventListener("visibilitychange", updateCountdowns);
}());
