/**
 * Page Doc Banner Collapsible Toggle
 * Listens for clicks on any button with ID starting with "doc-btn-"
 * and toggles the corresponding collapse container "doc-collapse-".
 */
document.addEventListener('click', function(event) {
    const btn = event.target.closest('button[id^="doc-btn-"]');
    if (!btn) return;
    
    event.preventDefault();
    const btnId = btn.id;
    const cleanPath = btnId.replace('doc-btn-', '');
    const collapseId = 'doc-collapse-' + cleanPath;
    
    const collapseElem = document.getElementById(collapseId);
    if (!collapseElem) return;
    
    // Toggle standard Bootstrap collapse class and inline style
    const isShowing = collapseElem.classList.contains('show');
    if (isShowing) {
        collapseElem.classList.remove('show');
        collapseElem.style.display = 'none';
        const arrow = btn.querySelector('span:last-child');
        if (arrow) arrow.textContent = ' ▾';
    } else {
        collapseElem.classList.add('show');
        collapseElem.style.display = 'block';
        const arrow = btn.querySelector('span:last-child');
        if (arrow) arrow.textContent = ' ▴';
    }
});
