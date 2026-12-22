// SPDX-License-Identifier: GPL-3.0-or-later
.pragma library

// Home's suggestion chips (Dec 21): one centred line when they fit,
// otherwise the fewest rows that fit, as even as possible (3 + 2, never 4 + 1),
// each row centred. Tested in tests/test_chip_rows.py.

// Splits chips of the given widths into rows: [[0, 1, 2], [3, 4]].
function rows(widths, available, spacing) {
    var count = widths.length
    if (count === 0)
        return []
    for (var rowCount = 1; rowCount < count; rowCount++) {
        var split = evenSplit(count, rowCount)
        if (split.every(function(row) { return rowWidth(widths, row, spacing) <= available }))
            return split
    }
    return evenSplit(count, count)              // one chip per row
}

// count chips into rowCount rows, earlier rows one longer when it doesn't divide.
function evenSplit(count, rowCount) {
    var result = []
    var next = 0
    for (var row = 0; row < rowCount; row++) {
        var size = Math.floor(count / rowCount) + (row < count % rowCount ? 1 : 0)
        var members = []
        for (var i = 0; i < size; i++)
            members.push(next++)
        result.push(members)
    }
    return result
}

function rowWidth(widths, row, spacing) {
    var total = 0
    for (var i = 0; i < row.length; i++)
        total += widths[row[i]]
    return total + spacing * Math.max(0, row.length - 1)
}

// Where each chip goes: [{x, y}] by chip, plus the total height.
function place(widths, height, available, spacing, rowSpacing) {
    var split = rows(widths, available, spacing)
    var spots = []
    for (var r = 0; r < split.length; r++) {
        var x = Math.max(0, (available - rowWidth(widths, split[r], spacing)) / 2)
        for (var i = 0; i < split[r].length; i++) {
            spots[split[r][i]] = { x: Math.round(x), y: r * (height + rowSpacing) }
            x += widths[split[r][i]] + spacing
        }
    }
    var total = split.length ? split.length * height + (split.length - 1) * rowSpacing : 0
    return { spots: spots, height: total, rows: split.length }
}
