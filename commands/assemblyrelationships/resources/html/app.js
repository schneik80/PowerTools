// Assembly Relationships palette: tree above, properties of the selected row below.
//
// First paint comes from init.js (window.__ptInit). After that Python pushes:
//   setState      {theme, tree | message, progress?}
//   setProgress   {done, total}
//   setProperties {key, sections, analyze?, components?}
//   scanned       {}             the values behind the page may have changed
//   setError      {message}
(function () {
    "use strict";

    var state = {};
    var props = null;          // last setProperties
    var selected = null;       // key of the row shown below
    var picked = "";           // id of the highlighted row (item or component)
    var cursor = "";           // id of the row the keyboard is on
    var open = {};             // row id -> expanded? (absent = default)
    var folded = {};           // section title -> collapsed? (kept from row to row)
    var found = {};            // capture key -> components its analysis found
    var waiting = null;        // timer that shows "Reading..." if Fusion is slow

    var $ = function (id) { return document.getElementById(id); };
    var treeEl = $("tree"), propsEl = $("props"), errorEl = $("error");

    function send(action, payload) {
        try { adsk.fusionSendData(action, JSON.stringify(payload || {})); }
        catch (e) { console.log("[Assembly Relationships] not sent:", action, e); }
    }

    function el(tag, className, text) {
        var n = document.createElement(tag);
        if (className) n.className = className;
        if (text !== undefined) n.textContent = text;
        return n;
    }

    // --- Tree ---------------------------------------------------------------

    function isOpen(row) {
        return row.id in open ? open[row.id] : row.level === 1;
    }

    // Every row currently on show, top to bottom.
    function visibleRows() {
        var rows = [];
        (state.tree || []).forEach(function (group) {
            var g = { id: "g:" + group.key, level: 1, name: group.label,
                      detail: String(group.items.length), children: group.items.length };
            rows.push(g);
            if (!isOpen(g)) return;
            group.items.forEach(function (item) {
                var parts = found[item.key] || item.components;
                var r = { id: item.key, level: 2, name: item.name, item: item,
                          detail: [item.detail, item.owner && "in " + item.owner]
                              .filter(Boolean).join(" "),
                          children: parts.length };
                rows.push(r);
                if (!isOpen(r)) return;
                parts.forEach(function (part, i) {
                    rows.push({ id: item.key + "/" + i, level: 3, name: part.name,
                                parent: item.key, component: i, children: 0 });
                });
            });
        });
        return rows;
    }

    function stateLabel(item) {
        if (item.health) return { text: item.health, bad: true };
        if (item.rolledBack) return { text: "rolled back" };
        if (item.suppressed) return { text: "suppressed" };
        return null;
    }

    var CHEVRON = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6 4 10 8 6 12"/></svg>';

    function iconName(row) {
        if (row.level === 1) return "folder";
        if (row.level === 3) return "component";
        var joint = row.item.kind === "joints" || row.item.kind === "asBuiltJoints";
        return joint ? row.item.detail : row.item.kind;
    }

    function renderRow(row) {
        var n = el("div", "row");
        n.dataset.id = row.id;
        n.id = "row-" + row.id;
        n.style.paddingLeft = (row.level - 1) * 16 + "px";
        n.setAttribute("role", "treeitem");
        n.setAttribute("aria-level", row.level);
        n.setAttribute("aria-selected", row.id === picked);
        if (row.children) n.setAttribute("aria-expanded", isOpen(row));
        if (row.level === 1) n.classList.add("group");
        if (row.level === 3) n.classList.add("component");
        if (row.id === picked) n.classList.add("selected");
        if (row.id === cursor) n.classList.add("cursor");
        var twisty = el("span", "twisty" + (row.children && isOpen(row) ? " open" : ""));
        if (row.children) twisty.innerHTML = CHEVRON;
        n.appendChild(twisty);
        n.insertAdjacentHTML("beforeend", relationshipIcon(iconName(row)));
        n.appendChild(el("span", "name", row.name));
        n.appendChild(el("span", "detail", row.detail || ""));
        var label = row.item && stateLabel(row.item);
        if (label) {
            n.appendChild(el("span", "state" + (label.bad ? " bad" : ""), label.text));
            if (!label.bad) n.classList.add("dim");
        }
        return n;
    }

    function renderTree() {
        var top = treeEl.scrollTop, rows = visibleRows();
        var all = document.createDocumentFragment();
        rows.forEach(function (row) { all.appendChild(renderRow(row)); });
        if (!rows.length && !state.progress) {
            all.appendChild(el("div", "message", state.message ||
                "This document's timeline has no relationships. Those inside " +
                "referenced components are listed when you open that document."));
        }
        treeEl.replaceChildren(all);
        treeEl.scrollTop = top;
        if (cursor) treeEl.setAttribute("aria-activedescendant", "row-" + cursor);

        var count = (state.tree || []).reduce(function (n, g) { return n + g.items.length; }, 0);
        $("summary").textContent = state.tree
            ? count + (count === 1 ? " relationship" : " relationships") : "";
    }

    function rowById(id) {
        return visibleRows().filter(function (r) { return r.id === id; })[0];
    }

    function toggle(row, value) {
        if (!row.children) return;
        open[row.id] = value === undefined ? !isOpen(row) : value;
        renderTree();
    }

    function pick(row) {
        cursor = row.id;
        if (row.level === 1) { toggle(row); return; }
        picked = row.id;
        showError("");
        if (row.level === 3) {
            renderTree();
            send("select", { key: row.parent, component: row.component });
            return;
        }
        if (selected !== row.id) { selected = row.id; props = null; }
        renderTree();
        clearTimeout(waiting);
        // Blank only if the answer is slow, so quick ones do not flicker.
        waiting = setTimeout(function () {
            if (!props) propsEl.replaceChildren(el("div", "message", "Reading…"));
        }, 150);
        send("select", { key: row.id });
    }

    treeEl.addEventListener("click", function (e) {
        var n = e.target.closest(".row");
        var row = n && rowById(n.dataset.id);
        if (!row) return;
        if (e.target.closest(".twisty") && row.children) {
            cursor = row.id;
            toggle(row);
        } else pick(row);
    });

    treeEl.addEventListener("keydown", function (e) {
        var rows = visibleRows();
        if (!rows.length) return;
        var at = Math.max(0, rows.findIndex(function (r) { return r.id === cursor; }));
        var row = rows[at], to = null;
        if (e.key === "ArrowDown") to = rows[Math.min(at + 1, rows.length - 1)];
        else if (e.key === "ArrowUp") to = rows[Math.max(at - 1, 0)];
        else if (e.key === "Home") to = rows[0];
        else if (e.key === "End") to = rows[rows.length - 1];
        else if (e.key === "ArrowRight") {
            if (row.children && !isOpen(row)) toggle(row, true);
            else if (row.children) to = rows[at + 1];
        } else if (e.key === "ArrowLeft") {
            if (row.children && isOpen(row)) toggle(row, false);
            else for (var i = at; i >= 0 && !to; i--) if (rows[i].level < row.level) to = rows[i];
        } else if (e.key === "Enter" || e.key === " ") pick(row);
        else return;
        e.preventDefault();
        if (to) { cursor = to.id; renderTree(); }
        var n = treeEl.querySelector(".row.cursor");
        if (n) n.scrollIntoView({ block: "nearest" });
    });

    // --- Properties ---------------------------------------------------------

    function renderValue(row) {
        var td = el("td");
        if (row.type === "bool") {
            var box = el("input");
            box.type = "checkbox";
            box.checked = row.value;
            box.disabled = !row.editable;
            box.setAttribute("aria-label", row.label);
            box.addEventListener("change", function () { edit(row, box.checked); });
            td.appendChild(box);
            if (row.note) td.appendChild(el("span", "note", row.note));
        } else if (row.type === "input" && row.editable) {
            var field = el("div", "field"), input = el("input");
            input.type = "text";
            input.value = row.value;
            input.spellcheck = false;
            input.setAttribute("aria-label", row.label);
            input.addEventListener("change", function () { edit(row, input.value); });
            input.addEventListener("keydown", function (e) {
                if (e.key === "Enter") input.blur();
                if (e.key === "Escape") { input.value = row.value; input.blur(); }
            });
            field.appendChild(input);
            if (row.note) field.appendChild(el("span", "note", row.note));
            td.appendChild(field);
        } else {
            td.textContent = row.value;
            if (row.note) td.appendChild(el("span", "note", row.note));
        }
        return td;
    }

    function edit(row, value) {
        showError("");
        send("edit", { key: props.key, prop: row.prop, value: value });
    }

    // The heading of a section, which shows or hides *content*.
    function renderHeading(title, content) {
        var h = el("h2"), b = el("button", "fold");
        b.type = "button";
        var arrow = el("span", "twisty");
        arrow.innerHTML = CHEVRON;
        b.appendChild(arrow);
        b.appendChild(el("span", "", title));
        function show() {
            content.hidden = !!folded[title];
            arrow.classList.toggle("open", !folded[title]);
            b.setAttribute("aria-expanded", !folded[title]);
        }
        b.addEventListener("click", function () { folded[title] = !folded[title]; show(); });
        show();
        h.appendChild(b);
        return h;
    }

    function renderProps() {
        var all = document.createDocumentFragment();
        if (!props) {
            if (state.tree && state.tree.length)
                all.appendChild(el("div", "message", "Select a relationship to see its properties."));
            propsEl.replaceChildren(all);
            return;
        }
        props.sections.forEach(function (section) {
            var content = el("div");
            all.appendChild(renderHeading(section.title, content));
            all.appendChild(content);
            if (!section.rows.length) {
                content.appendChild(el("div", "message", section.empty || ""));
                return;
            }
            var table = el("table"), body = el("tbody");
            section.rows.forEach(function (row) {
                var tr = el("tr"), th = el("th", "", row.label);
                th.scope = "row";
                tr.appendChild(th);
                tr.appendChild(renderValue(row));
                body.appendChild(tr);
            });
            table.appendChild(body);
            content.appendChild(table);
        });
        if (props.analyze) {
            all.appendChild(el("div", "message",
                "Compare the assembly just before and just after this capture. " +
                "The timeline is rolled to that point and back."));
            var b = el("button", "btn", "Analyze");
            b.addEventListener("click", function () {
                b.disabled = true;
                b.textContent = "Analyzing…";
                showError("");
                send("analyze", { key: props.key });
            });
            all.appendChild(b);
        }
        propsEl.replaceChildren(all);
    }

    function showError(message) {
        errorEl.textContent = message;
        errorEl.hidden = !message;
    }

    // --- Messages from Python -------------------------------------------------

    function renderProgress() {
        var p = state.progress;
        $("progress").hidden = !p;
        if (!p) return;
        var percent = p.total ? Math.round(100 * p.done / p.total) : 0;
        $("progressText").textContent =
            "Reading relationships: " + p.done.toLocaleString() + " of " + p.total.toLocaleString();
        $("progressFill").style.width = percent + "%";
        document.querySelector(".bar").setAttribute("aria-valuenow", percent);
    }

    function setState(next) {
        state = next || {};
        document.body.className = state.theme === "light" ? "light" : "dark";
        var keys = {};
        (state.tree || []).forEach(function (g) {
            g.items.forEach(function (i) { keys[i.key] = true; });
        });
        // A key can only be missing for good once the scan has finished.
        if (!state.progress) {
            Object.keys(found).forEach(function (k) { if (!keys[k]) delete found[k]; });
            if (selected && !keys[selected]) {
                selected = props = null;
                picked = "";
                showError("");
            }
        }
        renderProgress();
        renderTree();
        // Redrawing would take an edit in progress away from the user.
        if (!propsEl.contains(document.activeElement)) renderProps();
    }

    var handlers = {
        setState: setState,
        setProgress: function (p) { state.progress = p; renderProgress(); },
        setProperties: function (p) {
            if (p.key !== selected) return;   // answer to an earlier click
            clearTimeout(waiting);
            props = p;
            if (p.components) found[p.key] = p.components;
            renderTree();
            renderProps();
        },
        scanned: function () {
            var typing = document.activeElement && document.activeElement.type === "text";
            if (selected && !typing) send("describe", { key: selected });
        },
        setError: function (p) {
            clearTimeout(waiting);
            showError(p.message);
            renderProps();
        }
    };

    window.fusionJavaScriptHandler = {
        handle: function (action, data) {
            try {
                if (handlers[action]) handlers[action](JSON.parse(data));
            } catch (e) { console.log("[Assembly Relationships]", action, e); }
            return "OK";
        }
    };

    // --- Splitter -------------------------------------------------------------

    function setSplit(y) {
        var top = treeEl.getBoundingClientRect().top;
        var room = document.body.clientHeight - top - 80;
        treeEl.style.flexBasis = Math.max(60, Math.min(y - top, room)) + "px";
    }
    var splitter = $("splitter");
    splitter.addEventListener("pointerdown", function (e) {
        splitter.setPointerCapture(e.pointerId);
        splitter.onpointermove = function (m) { setSplit(m.clientY); };
    });
    splitter.addEventListener("pointerup", function () { splitter.onpointermove = null; });
    splitter.addEventListener("keydown", function (e) {
        var step = { ArrowUp: -20, ArrowDown: 20 }[e.key];
        if (!step) return;
        e.preventDefault();
        setSplit(treeEl.getBoundingClientRect().bottom + step);
    });

    function setAll(value) {
        (state.tree || []).forEach(function (group) {
            open["g:" + group.key] = value;
            group.items.forEach(function (item) { open[item.key] = value; });
        });
        if (!rowById(cursor)) cursor = "";
        renderTree();
    }
    $("expandAll").addEventListener("click", function () { setAll(true); });
    $("collapseAll").addEventListener("click", function () { setAll(false); });

    $("refresh").addEventListener("click", function () { showError(""); send("refresh"); });

    // Fusion injects `adsk` a moment after the page loads.
    function ready(tries) {
        if (window.adsk && adsk.fusionSendData) send("htmlReady");
        else if (tries) setTimeout(function () { ready(tries - 1); }, 100);
    }

    setState(window.__ptInit || {});
    ready(50);
})();
