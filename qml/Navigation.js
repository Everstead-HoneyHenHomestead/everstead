// SPDX-License-Identifier: GPL-3.0-or-later
.pragma library

// One shared way to move between pages (all pages live in Main.qml's StackView).

// "← Home": straight back to the Home page, however deep the pages go
// (for example Home → Devices → Drives → My Files).
function goHome(stack) {
    if (stack && stack.depth > 1)
        stack.popToIndex(0)
}

// "← Back": one page back.
function goBack(stack) {
    if (stack && stack.depth > 1)
        stack.pop()
}
