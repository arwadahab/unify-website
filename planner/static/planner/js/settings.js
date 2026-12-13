(function () {
  const dialog = document.querySelector("[data-delete-dialog]");
  const openButton = document.querySelector("[data-open-delete]");
  const closeButton = document.querySelector("[data-close-delete]");
  if (!dialog || !openButton) return;

  openButton.addEventListener("click", function () {
    if (typeof dialog.showModal === "function") dialog.showModal();
  });
  if (closeButton) closeButton.addEventListener("click", function () { dialog.close(); });
  dialog.addEventListener("click", function (event) {
    if (event.target === dialog) dialog.close();
  });
})();
