(() => {
  function updateGradePoints(select) {
    const form = select.closest("form");
    const pointsField = form && form.querySelector('[name="grade_points"]');
    if (!pointsField) return;

    const points = JSON.parse(select.dataset.gradePoints || "{}");
    pointsField.value = points[select.value] || "";
  }

  document.addEventListener("change", (event) => {
    if (event.target.matches('[name="letter_grade"][data-grade-points]')) {
      updateGradePoints(event.target);
    }
  });

  function initialize(root) {
    if (root.matches && root.matches('[name="letter_grade"][data-grade-points]')) {
      updateGradePoints(root);
    }
    root.querySelectorAll?.('[name="letter_grade"][data-grade-points]').forEach(updateGradePoints);
  }

  initialize(document);
  new MutationObserver((mutations) => {
    mutations.forEach((mutation) => mutation.addedNodes.forEach(initialize));
  }).observe(document.body, { childList: true, subtree: true });
})();
