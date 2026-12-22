// SPDX-License-Identifier: GPL-3.0-or-later
.pragma library

// Selection rules for lists of files (My Files). Pure functions: they take
// the list's paths (in the order shown), the selected paths, the anchor
// (where a Shift range starts) and return the new state:
// {selected: [paths, in list order], anchor: index, current: index}.
// Tested in tests/test_file_clipboard.py.

function _inOrder(paths, chosen) {
    var set = {}
    for (var i = 0; i < chosen.length; i++)
        set[chosen[i]] = true
    return paths.filter(function(p) { return set[p] === true })
}

function _valid(paths, index) {
    return index >= 0 && index < paths.length
}

// Click: just this one.
function only(paths, index) {
    if (!_valid(paths, index))
        return { selected: [], anchor: -1, current: -1 }
    return { selected: [paths[index]], anchor: index, current: index }
}

// Ctrl+click or Space: add or remove this one; it becomes the anchor.
function toggle(paths, selected, index) {
    if (!_valid(paths, index))
        return { selected: _inOrder(paths, selected), anchor: -1, current: -1 }
    var path = paths[index]
    var next = selected.filter(function(p) { return p !== path })
    if (next.length === selected.length)
        next.push(path)
    return { selected: _inOrder(paths, next), anchor: index, current: index }
}

// Shift+click or Shift+arrow: everything from the anchor to here. The anchor stays.
function range(paths, anchor, index) {
    if (!_valid(paths, index))
        return { selected: [], anchor: anchor, current: -1 }
    if (!_valid(paths, anchor))
        anchor = index
    var low = Math.min(anchor, index), high = Math.max(anchor, index)
    return { selected: paths.slice(low, high + 1), anchor: anchor, current: index }
}

// Ctrl+A.
function all(paths, current) {
    return { selected: paths.slice(0), anchor: paths.length > 0 ? 0 : -1,
             current: _valid(paths, current) ? current : (paths.length > 0 ? 0 : -1) }
}

// Esc.
function none() {
    return { selected: [], anchor: -1, current: -1 }
}

// A mouse click with the modifiers held.
function click(paths, selected, anchor, index, shift, ctrl) {
    if (shift)
        return range(paths, anchor, index)
    if (ctrl)
        return toggle(paths, selected, index)
    return only(paths, index)
}

// Right-click: inside the selection it stays (the menu acts on all of it);
// outside it, just that item.
function rightClick(paths, selected, anchor, index) {
    if (_valid(paths, index) && selected.indexOf(paths[index]) >= 0)
        return { selected: _inOrder(paths, selected), anchor: anchor, current: index }
    return only(paths, index)
}

// Arrow keys (and Home/End): Shift extends from the anchor, Ctrl moves
// without changing the selection, otherwise just the new one.
function move(paths, selected, anchor, current, index, shift, ctrl) {
    if (paths.length === 0)
        return none()
    index = Math.max(0, Math.min(paths.length - 1, index))
    if (shift)
        return range(paths, _valid(paths, anchor) ? anchor : Math.max(0, current), index)
    if (ctrl)
        return { selected: _inOrder(paths, selected), anchor: anchor, current: index }
    return only(paths, index)
}
