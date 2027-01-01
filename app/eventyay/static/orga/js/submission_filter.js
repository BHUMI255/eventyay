onReady(() => {
    const pending = document.querySelector("#pending")
    // The id of the state field has a prefix on some pages, so the template names it.
    const stateField = document.getElementById(pending.dataset.stateField)
    const updatePendingVisibility = () => {
        pending.classList.toggle("d-none", !stateField.value)
    }
    stateField.addEventListener("change", updatePendingVisibility)
    updatePendingVisibility()
})
