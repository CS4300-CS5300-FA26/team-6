// Remembers which assignments were ticked while the student filters or pages the list.
(() => {
    const form = document.getElementById("study-plan-assignment-form");
    if (!form) return;

    const storageKey = `canvas-plus-study-plan-selection:${form.dataset.userId}`;
    let selectedIds = new Set();
    try {
        const savedIds = JSON.parse(sessionStorage.getItem(storageKey) || "[]");
        if (Array.isArray(savedIds)) {
            selectedIds = new Set(savedIds.filter((value) => typeof value === "string"));
        }
    } catch {}

    const checkboxes = Array.from(
        form.querySelectorAll('input[type="checkbox"][name="assignment_ids"]')
    );
    for (const checkbox of checkboxes) {
        checkbox.checked = selectedIds.has(checkbox.value);
        checkbox.addEventListener("change", () => {
            if (checkbox.checked) selectedIds.add(checkbox.value);
            else selectedIds.delete(checkbox.value);
            try {
                sessionStorage.setItem(storageKey, JSON.stringify(Array.from(selectedIds)));
            } catch {}
        });
    }

    form.addEventListener("submit", () => {
        const submittedIds = new Set(
            checkboxes.filter((checkbox) => checkbox.checked).map((checkbox) => checkbox.value)
        );
        for (const assignmentId of selectedIds) {
            if (submittedIds.has(assignmentId)) continue;
            const hiddenId = document.createElement("input");
            hiddenId.type = "hidden";
            hiddenId.name = "assignment_ids";
            hiddenId.value = assignmentId;
            form.appendChild(hiddenId);
        }
    });
})();
