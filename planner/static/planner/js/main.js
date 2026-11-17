(() => {
  const sidebar = document.getElementById("sidebar");
  const menuButton = document.getElementById("menu-button");
  const overlay = document.getElementById("menu-overlay");
  if (!sidebar || !menuButton || !overlay) return;

  const closeMenu = () => {
    sidebar.classList.remove("open");
    overlay.classList.remove("visible");
    menuButton.setAttribute("aria-expanded", "false");
  };

  menuButton.addEventListener("click", () => {
    const opening = !sidebar.classList.contains("open");
    sidebar.classList.toggle("open", opening);
    overlay.classList.toggle("visible", opening);
    menuButton.setAttribute("aria-expanded", String(opening));
  });
  overlay.addEventListener("click", closeMenu);
})();
