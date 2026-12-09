// Collapses the sidebar into a Menu button on phone-width screens.
(() => {
    const menuToggle = document.querySelector('.menu-toggle');
    const navigationLinks = document.getElementById('navigation-links');
    if (!menuToggle || !navigationLinks) return;

    const phoneScreen = window.matchMedia('(max-width: 40rem)');

    function setMenuExpanded(expanded) {
        menuToggle.setAttribute('aria-expanded', String(expanded));
        navigationLinks.hidden = !expanded;
    }

    setMenuExpanded(!phoneScreen.matches);
    phoneScreen.addEventListener('change', () => setMenuExpanded(!phoneScreen.matches));
    menuToggle.addEventListener('click', () => setMenuExpanded(navigationLinks.hidden));
})();
