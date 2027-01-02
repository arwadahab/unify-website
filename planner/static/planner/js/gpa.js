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

  // Every subject row on the page; "included" is false for unchecked custom rows.
  function currentItems() {
    const makeItem = (row, letter, included) => ({
      row,
      letter,
      included,
      credits: Number(row.dataset.creditTenths || 0),
      course: row.dataset.course,
      order: Number(row.dataset.order),
    });
    if (mode === "custom") {
      return customRows.map((row) => makeItem(
        row, row.dataset.letter, row.querySelector('input[name="subject"]').checked,
      ));
    }
    return gradeSelects.map((select) => makeItem(select.closest("tr"), select.value, true));
  }

  // Same rule as retaken_ids() in gpa_utils.py: a newer graded attempt at the
  // same course replaces the older ones. An empty grade, P or W replaces nothing.
  function findRetaken(items) {
    const newest = new Map();
    const replaced = new Set();
    [...items].sort((first, second) => first.order - second.order).forEach((item) => {
      if (gradePointsTenths(item.letter) === null) return;
      if (newest.has(item.course)) replaced.add(newest.get(item.course));
      newest.set(item.course, item);
    });
    return replaced;
  }

  function renderStatus(item, retaken) {
    const status = item.row.querySelector("[data-row-status]");
    const counted = gradePointsTenths(item.letter) !== null && item.credits > 0;
    status.textContent = !counted ? "Not counted" : retaken ? "Retaken, not counted" : "";
    status.hidden = counted && !retaken;
  }

  function updateGradeDetails(select) {
    const row = select.closest("tr");
    const pointsTenths = gradePointsTenths(select.value);
    const pointDisplay = row.querySelector(`[data-points-for="${select.name}"]`);
    pointDisplay.textContent = pointsTenths === null ? "" : (pointsTenths / 10).toFixed(2);
  }

  function updateUnsavedState() {
    const changed = gradeSelects.some((select) => select.value !== select.dataset.savedGrade);
    if (unsavedNode) unsavedNode.hidden = !changed;
    if (secondaryReset) secondaryReset.hidden = !changed;
  }

  function renderSummary() {
    const items = currentItems();
    const included = items.filter((item) => item.included);
    const retaken = findRetaken(included);
    items.forEach((item) => renderStatus(item, retaken.has(item)));
    const summary = summarize(included.filter((item) => !retaken.has(item)), mode === "all");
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
