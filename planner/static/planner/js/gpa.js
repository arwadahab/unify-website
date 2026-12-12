(() => {
  const page = document.querySelector(".gpa-page");
  const pointsNode = document.getElementById("gpa-grade-points");
  if (!page || !pointsNode) return;

  const points = JSON.parse(pointsNode.textContent);
  const mode = page.dataset.mode;
  const gradeSelects = [...document.querySelectorAll("#gpa-grades-form select[name^='grade_']")];
  const customRows = [...document.querySelectorAll("[data-custom-row]")];
  const valueNode = document.getElementById("gpa-value");
  const creditsNode = document.getElementById("gpa-credits");
  const qualityNode = document.getElementById("gpa-quality-points");
  const countNode = document.getElementById("gpa-subject-count");
  const hintNode = document.getElementById("gpa-empty-hint");
  const unsavedNode = document.getElementById("gpa-unsaved");
  const resetButton = document.getElementById("gpa-reset");
  const secondaryReset = document.getElementById("gpa-reset-secondary");

  function roundHalfUp(numerator, denominator) {
    return Math.floor((2 * numerator + denominator) / (2 * denominator));
  }

  function gradePointsTenths(letter) {
    if (!(letter in points)) return null;
    return Math.round(Number(points[letter]) * 10);
  }

  function summarize(items, includeStartingPoint) {
    let qualityThousandths = 0;
    let creditTenths = 0;
    let subjectCount = 0;

    items.forEach(({ letter, credits }) => {
      const pointsTenths = gradePointsTenths(letter);
      if (pointsTenths === null || credits <= 0) return;
      qualityThousandths += pointsTenths * credits * 10;
      creditTenths += credits;
      subjectCount += 1;
    });

    if (includeStartingPoint) {
      const previousCredits = Number(page.dataset.startCreditsTenths || 0);
      const previousGpaHundredths = Number(page.dataset.startGpaHundredths || 0);
      qualityThousandths += previousCredits * previousGpaHundredths;
      creditTenths += previousCredits;
    }

    const gpaHundredths = creditTenths
      ? roundHalfUp(qualityThousandths, creditTenths)
      : null;
    return {
      gpaHundredths,
      credits: creditTenths / 10,
      qualityPointsCents: roundHalfUp(qualityThousandths, 10),
      subjectCount,
    };
  }

  function currentItems() {
    if (mode === "custom") {
      return customRows
        .filter((row) => row.querySelector('input[name="subject"]').checked)
        .map((row) => ({
          letter: row.dataset.letter,
          credits: Number(row.dataset.creditTenths || 0),
        }));
    }
    return gradeSelects.map((select) => ({
      letter: select.value,
      credits: Number(select.closest("tr").dataset.creditTenths || 0),
    }));
  }

  function updateGradeDetails(select) {
    const row = select.closest("tr");
    const pointsTenths = gradePointsTenths(select.value);
    const pointDisplay = row.querySelector(`[data-points-for="${select.name}"]`);
    const status = row.querySelector(`[data-status-for="${select.name}"]`);
    pointDisplay.textContent = pointsTenths === null ? "" : (pointsTenths / 10).toFixed(2);
    status.hidden = pointsTenths !== null && Number(row.dataset.creditTenths) > 0;
  }

  function updateUnsavedState() {
    const changed = gradeSelects.some((select) => select.value !== select.dataset.savedGrade);
    if (unsavedNode) unsavedNode.hidden = !changed;
    if (secondaryReset) secondaryReset.hidden = !changed;
  }

  function renderSummary() {
    const summary = summarize(currentItems(), mode === "all");
    valueNode.textContent = summary.gpaHundredths === null
      ? "-"
      : (summary.gpaHundredths / 100).toFixed(2);
    creditsNode.textContent = summary.credits.toFixed(1);
    qualityNode.textContent = (summary.qualityPointsCents / 100).toFixed(2);
    countNode.textContent = String(summary.subjectCount);
    hintNode.hidden = summary.gpaHundredths !== null;
    updateUnsavedState();
  }

  gradeSelects.forEach((select) => {
    updateGradeDetails(select);
    select.addEventListener("change", () => {
      updateGradeDetails(select);
      renderSummary();
    });
  });

  document.querySelectorAll("[data-select-term]").forEach((button) => {
    button.addEventListener("click", () => {
      button.closest("[data-custom-term]").querySelectorAll('input[name="subject"]').forEach((box) => {
        box.checked = true;
      });
      renderSummary();
    });
  });
  document.querySelectorAll("[data-clear-term]").forEach((button) => {
    button.addEventListener("click", () => {
      button.closest("[data-custom-term]").querySelectorAll('input[name="subject"]').forEach((box) => {
        box.checked = false;
      });
      renderSummary();
    });
  });
  customRows.forEach((row) => {
    row.querySelector('input[name="subject"]').addEventListener("change", renderSummary);
  });

  function resetGrades() {
    gradeSelects.forEach((select) => {
      select.value = select.dataset.savedGrade;
      updateGradeDetails(select);
    });
    renderSummary();
  }
  resetButton?.addEventListener("click", resetGrades);
  secondaryReset?.addEventListener("click", resetGrades);

  document.querySelectorAll("[data-confirm-snapshot]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm("Delete this saved GPA?")) event.preventDefault();
    });
  });

  renderSummary();
})();
