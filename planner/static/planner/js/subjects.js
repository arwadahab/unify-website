(() => {
  const catalogNode = document.getElementById("catalog-data");
  const addDialog = document.getElementById("add-subject-dialog");
  if (!catalogNode || !addDialog) return;

  const catalog = JSON.parse(catalogNode.textContent);
  const termSelect = document.getElementById("add-term-select");
  const departmentSelect = document.getElementById("catalog-department");
  const semesterSelect = document.getElementById("catalog-semester");
  const searchInput = document.getElementById("catalog-search-input");
  const clearSearchButton = document.getElementById("clear-catalog-search");
  const hideAddedButton = document.getElementById("hide-added-toggle");
  const courseList = document.getElementById("catalog-course-list");
  const dropZone = document.getElementById("subject-drop-zone");
  const stagedList = document.getElementById("staged-course-list");
  const emptyDropState = document.getElementById("drop-zone-empty");
  const dropTitle = document.getElementById("drop-zone-title");
  const dropHint = document.getElementById("drop-zone-hint");
  const duplicateMessage = document.getElementById("duplicate-message");
  const duplicateMessageText = document.getElementById("duplicate-message-text");
  const liveRegion = document.getElementById("catalog-live-region");
  const termNotice = document.getElementById("term-change-notice");
  const saveButton = document.getElementById("save-staged-subjects");
  const editDialog = document.getElementById("subject-edit-drawer");
  const editContent = document.getElementById("subject-drawer-content");
  const coursesById = new Map(catalog.courses.map((course) => [String(course.id), course]));
  let staged = [];
  let hideAdded = false;
  let duplicateTimer;
  let openingButton = null;
  let activeMobileTab = "catalog";

  const makeOption = (value, label) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    return option;
  };

  catalog.terms.forEach((term) => termSelect.append(makeOption(term, term)));
  termSelect.value = catalog.current_term;
  catalog.departments.forEach((department) => {
    departmentSelect.append(makeOption(department.value, department.label));
  });
  catalog.semester_options.forEach((semester) => {
    semesterSelect.append(makeOption(semester.value, semester.label));
  });

  try {
    const rememberedDepartment = localStorage.getItem("subjectsDepartment");
    if (catalog.departments.some((department) => department.value === rememberedDepartment)) {
      departmentSelect.value = rememberedDepartment;
    }
  } catch (error) {
    // The catalog still works if browser storage is unavailable.
  }

  function currentTerm() {
    return termSelect.value;
  }

  function selectedTermCourseIds() {
    return new Set((catalog.enrolled_by_term[currentTerm()] || []).map(String));
  }

  function isAdded(courseId) {
    return selectedTermCourseIds().has(String(courseId)) || staged.some((item) => String(item.course.id) === String(courseId));
  }

  function getDepartmentPlacements(course) {
    return course.placements
      .filter((placement) => placement.department === departmentSelect.value)
      .sort((first, second) => first.term_order - second.term_order);
  }

  function matchesSemester(placement) {
    const selectedSemester = semesterSelect.value;
    if (selectedSemester === "all") return true;
    if (selectedSemester === "training") {
      return placement.kind === "training" || placement.semester_no === null || /training|industrial/i.test(placement.term_name);
    }
    return String(placement.semester_no) === selectedSemester;
  }

  function makeElement(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  }

  function renderCourseCard(course, placements) {
    const card = makeElement("article", "catalog-course-card");
    const added = isAdded(course.id);
    card.dataset.courseId = course.id;
    card.draggable = !added && window.matchMedia("(min-width: 701px)").matches;
    if (added) card.classList.add("is-added");

    if (!added) {
      const grip = makeElement("span", "catalog-grip");
      grip.setAttribute("aria-hidden", "true");
      grip.innerHTML = '<i class="fa-solid fa-grip-vertical"></i>';
      card.append(grip);
    }

    card.append(makeElement("span", "subject-code catalog-code", course.code));
    const content = makeElement("div", "catalog-course-copy");
    content.append(makeElement("strong", "catalog-course-name", course.name));
    const metadata = makeElement("div", "catalog-course-meta");
    metadata.append(makeElement("span", "credit-chip", `${course.credits} credit hrs`));
    const earliest = placements[0];
    if (earliest) {
      metadata.append(makeElement("span", "catalog-placement-label", `${earliest.term_name} · ${earliest.level}`));
    }
    const electiveSlots = placements
      .filter((placement) => placement.kind === "elective" && placement.elective_slot)
      .map((placement) => placement.elective_slot);
    electiveSlots.forEach((slot) => metadata.append(makeElement("span", "elective-slot-pill", slot)));
    content.append(metadata);
    card.append(content);

    if (added) {
      const addedState = makeElement("span", "course-added-state");
      addedState.innerHTML = '<i class="fa-solid fa-check" aria-hidden="true"></i>';
      addedState.append(document.createTextNode(" Added"));
      card.append(addedState);
    } else {
      const addButton = makeElement("button", "catalog-add-button");
      addButton.type = "button";
      addButton.setAttribute("aria-label", `Add ${course.name}`);
      addButton.innerHTML = '<i class="fa-solid fa-plus" aria-hidden="true"></i>';
      card.append(addButton);
    }
    return card;
  }

  function renderCatalog() {
    courseList.replaceChildren();
    const query = searchInput.value.trim().toLowerCase();
    const matchingCourses = catalog.courses
      .map((course) => ({ course, placements: getDepartmentPlacements(course) }))
      .filter(({ course, placements }) => {
        if (!placements.some(matchesSemester)) return false;
        if (hideAdded && isAdded(course.id)) return false;
        const matchesSearch = `${course.code} ${course.name}`.toLowerCase().includes(query);
        return matchesSearch;
      })
      .sort((first, second) => {
        const firstPlacement = first.placements[0];
        const secondPlacement = second.placements[0];
        const orderDifference = firstPlacement.term_order - secondPlacement.term_order;
        if (orderDifference) return orderDifference;
        const kindOrder = { required: 0, elective: 1, training: 2 };
        const kindDifference = (kindOrder[firstPlacement.kind] || 0) - (kindOrder[secondPlacement.kind] || 0);
        return kindDifference || first.course.code.localeCompare(second.course.code);
      });

    matchingCourses.forEach(({ course, placements }) => {
      courseList.append(renderCourseCard(course, placements));
    });

    if (!matchingCourses.length) {
      const empty = makeElement("div", "catalog-no-results");
      const icon = makeElement("span", "subjects-empty-icon");
      icon.innerHTML = '<i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i>';
      empty.append(icon);
      empty.append(makeElement("strong", "", "No courses match your search"));
      empty.append(makeElement("span", "", "Try a different course code or name."));
      courseList.append(empty);
    }
    clearSearchButton.hidden = !searchInput.value;
  }

  function updateCounts() {
    const number = staged.length;
    const creditTotal = staged.reduce((total, item) => total + item.course.credits, 0);
    document.querySelector(".selected-count-pill").classList.toggle("has-items", number > 0);
    document.querySelectorAll(".staged-count").forEach((node) => { node.textContent = number; });
    document.getElementById("staged-credits").textContent = creditTotal;
    document.getElementById("mobile-staged-credits").textContent = creditTotal;
    saveButton.textContent = number === 1 ? "Add 1 subject" : `Add ${number} subjects`;
    saveButton.disabled = number === 0;
  }

  function renderStaged() {
    stagedList.replaceChildren();
    emptyDropState.hidden = staged.length > 0;
    dropTitle.textContent = `Drag courses here to add them to ${currentTerm()}`;
    document.getElementById("selected-term-title").textContent = currentTerm();
    staged.forEach((item) => {
      const card = makeElement("article", "staged-course-card");
      card.dataset.courseId = item.course.id;
      const top = makeElement("div", "staged-card-top");
      const courseTags = makeElement("div", "staged-course-tags");
      courseTags.append(makeElement("span", "subject-code", item.course.code));
      courseTags.append(makeElement("span", "credit-chip", `${item.course.credits} credit hrs`));
      top.append(courseTags);
      const removeButton = makeElement("button", "staged-remove-button");
      removeButton.type = "button";
      removeButton.dataset.removeCourse = item.course.id;
      removeButton.setAttribute("aria-label", `Remove ${item.course.name} from selected subjects`);
      removeButton.innerHTML = '<i class="fa-solid fa-xmark" aria-hidden="true"></i>';
      top.append(removeButton);
      card.append(top);
      card.append(makeElement("strong", "staged-course-name", item.course.name));
      const instructor = document.createElement("input");
      instructor.type = "text";
      instructor.maxLength = 100;
      instructor.dir = "auto";
      instructor.value = item.instructor;
      instructor.placeholder = "Doctor name (optional)";
      instructor.setAttribute("aria-label", `Doctor name for ${item.course.name} (optional)`);
      instructor.addEventListener("input", () => { item.instructor = instructor.value; });
      card.append(instructor);
      stagedList.append(card);
    });
    updateCounts();
  }

  function showDuplicate() {
    window.clearTimeout(duplicateTimer);
    duplicateMessageText.textContent = `Already in ${currentTerm()}`;
    duplicateMessage.hidden = false;
    dropZone.classList.add("is-duplicate");
    liveRegion.textContent = `Already in ${currentTerm()}`;
    duplicateTimer = window.setTimeout(() => {
      duplicateMessage.hidden = true;
      dropZone.classList.remove("is-duplicate");
    }, 1500);
  }

  function stageCourse(courseId) {
    const course = coursesById.get(String(courseId));
    if (!course) return;
    if (isAdded(course.id)) {
      showDuplicate();
      return;
    }
    staged.push({ course, instructor: "" });
    liveRegion.textContent = `${course.name} added to the selection.`;
    renderStaged();
    renderCatalog();
  }

  function setMobileTab(tab) {
    activeMobileTab = tab;
    addDialog.classList.toggle("mobile-show-selected", tab === "selected");
    addDialog.querySelectorAll(".mobile-catalog-tab").forEach((button) => {
      const active = button.dataset.mobileTab === tab;
      button.classList.toggle("active", active);
      button.setAttribute("aria-current", active ? "page" : "false");
    });
  }

  function resetDialog() {
    staged = [];
    searchInput.value = "";
    semesterSelect.value = "all";
    termSelect.value = catalog.current_term;
    termNotice.hidden = true;
    duplicateMessage.hidden = true;
    dropZone.classList.remove("is-duplicate");
    setMobileTab("catalog");
    renderStaged();
    renderCatalog();
  }

  document.querySelectorAll(".open-add-subjects").forEach((button) => {
    button.addEventListener("click", () => {
      openingButton = button;
      resetDialog();
      addDialog.showModal();
      searchInput.focus();
    });
  });
  addDialog.querySelectorAll(".close-add-dialog").forEach((button) => {
    button.addEventListener("click", () => addDialog.close());
  });
  addDialog.addEventListener("close", () => {
    if (openingButton) openingButton.focus();
  });
  addDialog.addEventListener("click", (event) => {
    if (event.target === addDialog) addDialog.close();
  });

  departmentSelect.addEventListener("change", () => {
    try {
      localStorage.setItem("subjectsDepartment", departmentSelect.value);
    } catch (error) {
      // Saving this preference is optional.
    }
    renderCatalog();
  });
  semesterSelect.addEventListener("change", renderCatalog);
  searchInput.addEventListener("input", renderCatalog);
  clearSearchButton.addEventListener("click", () => {
    searchInput.value = "";
    renderCatalog();
    searchInput.focus();
  });
  hideAddedButton.addEventListener("click", () => {
    hideAdded = !hideAdded;
    hideAddedButton.setAttribute("aria-checked", String(hideAdded));
    hideAddedButton.classList.toggle("is-on", hideAdded);
    renderCatalog();
  });
  termSelect.addEventListener("change", () => {
    const enrolled = selectedTermCourseIds();
    const previousCount = staged.length;
    staged = staged.filter((item) => !enrolled.has(String(item.course.id)));
    const removed = previousCount - staged.length;
    if (removed) {
      termNotice.textContent = `${removed} course${removed === 1 ? "" : "s"} removed because ${removed === 1 ? "it is" : "they are"} already in ${currentTerm()}.`;
      termNotice.hidden = false;
    } else {
      termNotice.hidden = true;
    }
    renderStaged();
    renderCatalog();
  });

  addDialog.addEventListener("click", (event) => {
    const addButton = event.target.closest(".catalog-add-button");
    if (addButton) {
      stageCourse(addButton.closest(".catalog-course-card").dataset.courseId);
      return;
    }
    const removeButton = event.target.closest("[data-remove-course]");
    if (removeButton) {
      staged = staged.filter((item) => String(item.course.id) !== String(removeButton.dataset.removeCourse));
      renderStaged();
      renderCatalog();
    }
  });

  addDialog.addEventListener("dragstart", (event) => {
    const card = event.target.closest(".catalog-course-card");
    if (!card || card.classList.contains("is-added")) return;
    event.dataTransfer.setData("text/plain", card.dataset.courseId);
    event.dataTransfer.effectAllowed = "copy";
    card.classList.add("dragging");
  });
  addDialog.addEventListener("dragend", (event) => {
    const card = event.target.closest(".catalog-course-card");
    if (card) card.classList.remove("dragging");
    dropZone.classList.remove("drag-over");
  });
  dropZone.addEventListener("dragover", (event) => {
    if (!event.dataTransfer.types.includes("text/plain")) return;
    event.preventDefault();
    dropZone.classList.add("drag-over");
    dropHint.classList.add("visible");
  });
  dropZone.addEventListener("dragleave", (event) => {
    if (!dropZone.contains(event.relatedTarget)) {
      dropZone.classList.remove("drag-over");
      dropHint.classList.remove("visible");
    }
  });
  dropZone.addEventListener("drop", (event) => {
    event.preventDefault();
    dropZone.classList.remove("drag-over");
    dropHint.classList.remove("visible");
    stageCourse(event.dataTransfer.getData("text/plain"));
  });

  addDialog.querySelectorAll(".mobile-catalog-tab").forEach((button) => {
    button.addEventListener("click", () => setMobileTab(button.dataset.mobileTab));
  });

  function getCookie(name) {
    const entry = document.cookie.split(";").map((value) => value.trim()).find((value) => value.startsWith(`${name}=`));
    return entry ? decodeURIComponent(entry.slice(name.length + 1)) : "";
  }

  saveButton.addEventListener("click", async () => {
    if (!staged.length) return;
    const originalText = saveButton.textContent;
    saveButton.disabled = true;
    saveButton.textContent = "Adding...";
    try {
      const response = await fetch(addDialog.dataset.addUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCookie("csrftoken"),
        },
        body: JSON.stringify({
          term: currentTerm(),
          items: staged.map((item) => ({ course_id: item.course.id, instructor: item.instructor.trim() })),
        }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Could not add subjects.");
      addDialog.close();
      window.location.href = `${window.location.pathname}?term=${encodeURIComponent(currentTerm())}`;
    } catch (error) {
      liveRegion.textContent = error.message;
      saveButton.disabled = false;
      saveButton.textContent = originalText;
    }
  });

  async function openEditDrawer(link) {
    const response = await fetch(link.href, { headers: { "X-Requested-With": "XMLHttpRequest" } });
    if (!response.ok) {
      window.location.href = link.href;
      return;
    }
    editContent.innerHTML = await response.text();
    editDialog.showModal();
    const firstControl = editContent.querySelector("select, input");
    if (firstControl) firstControl.focus();
  }

  document.querySelectorAll(".subject-edit-trigger").forEach((link) => {
    link.addEventListener("click", (event) => {
      event.preventDefault();
      openEditDrawer(link).catch(() => { window.location.href = link.href; });
    });
  });

  editDialog.addEventListener("click", (event) => {
    if (event.target === editDialog) editDialog.close();
    if (event.target.closest(".close-edit-drawer")) editDialog.close();
  });
  document.addEventListener("submit", async (event) => {
    const form = event.target.closest("[data-ajax-edit-form]");
    if (!form) return;
    event.preventDefault();
    const response = await fetch(form.action, {
      method: "POST",
      headers: {
        "X-Requested-With": "XMLHttpRequest",
        "X-CSRFToken": getCookie("csrftoken"),
      },
      body: new FormData(form),
    });
    if (response.ok) {
      const result = await response.json();
      if (result.ok) window.location.reload();
      return;
    }
    if (response.status === 422) {
      editContent.innerHTML = await response.text();
      const invalid = editContent.querySelector(".has-error input, .has-error select");
      if (invalid) invalid.focus();
    }
  });

  renderStaged();
  renderCatalog();
})();
