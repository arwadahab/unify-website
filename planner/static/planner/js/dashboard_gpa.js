document.addEventListener("DOMContentLoaded", () => {
  const revealButton = document.getElementById("dashboard-gpa-reveal");
  const gpaNumber = document.getElementById("dashboard-gpa-number");

  if (!revealButton || !gpaNumber) return;

  revealButton.addEventListener("click", () => {
    const isHidden = gpaNumber.hidden;
    gpaNumber.hidden = !isHidden;
    revealButton.textContent = isHidden ? "Hide GPA" : "Show GPA";
    revealButton.setAttribute("aria-expanded", String(isHidden));
  });
});
