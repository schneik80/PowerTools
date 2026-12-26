// Tree icons, drawn for this palette on a 16 x 16 grid.
//
// Two tones, like Fusion's browser: class "a" is the neutral line, "b" the
// accent that tells one type from another. Colours come from style.css, so the
// icons follow the theme.
(function () {
    "use strict";

    function part(cls, d) { return '<path class="' + cls + '" d="' + d + '"/>'; }

    var CUBE = "M8 1.8 13.5 4.8V11.2L8 14.2 2.5 11.2V4.8Z M2.5 4.8 8 7.8 13.5 4.8 M8 7.8V14.2";
    var BASE = "M3 13.5H13";
    var SHAPES = {
        folder: '<path class="f" d="M1.5 3.5H6L7.5 5H14.5V12.5H1.5Z"/>',
        component: part("a", CUBE),

        // Joints: what is free to move is in the accent.
        Rigid: part("a", "M2.5 9.5H13.5V13.5H2.5Z") + part("b", "M5 9.5V3.5H11V9.5 M5 9.5 11 3.5"),
        Revolute: part("a", "M8 2V14") + part("b", "M4.5 5.5C1 7.5 3 11 8 11S15 7.5 11.5 5.5 M13.6 4.9 11.3 5.4 12 7.7"),
        Slider: part("a", BASE + " M5 6.5H11V13.5") + part("a", "M5 6.5V13.5") + part("b", "M2 3.5H14 M4 1.8 2 3.5 4 5.2 M12 1.8 14 3.5 12 5.2"),
        Cylindrical: part("a", "M5 4.5V12.5C5 14.2 11 14.2 11 12.5V4.5 M5 4.5C5 2.8 11 2.8 11 4.5S5 6.2 5 4.5") + part("b", "M14 3V13 M12.6 4.6 14 3 15.4 4.6 M12.6 11.4 14 13 15.4 11.4"),
        "Pin-Slot": part("a", "M4.5 5.5H11.5A2.5 2.5 0 0 1 11.5 10.5H4.5A2.5 2.5 0 0 1 4.5 5.5Z") + '<circle class="d" cx="5.5" cy="8" r="1.6"/>' + part("b", "M8.5 8H12"),
        Planar: part("a", "M1.5 11 5 5.5H14.5L11 11Z") + part("b", "M8 8.2V2 M6.4 3.8 8 2 9.6 3.8"),
        Ball: part("a", "M3.2 8.5A5 5 0 0 0 12.8 8.5 M8 13.4V14.5 M5 14.5H11") + '<circle class="b" cx="8" cy="6.5" r="3.6"/>',

        constraints: part("a", "M2 2.5H7V13.5H2Z") + part("b", "M9.5 5H14V11H9.5Z M7 8H9.5"),
        captures: part("a", "M1.5 5H4.5L6 3H10L11.5 5H14.5V13H1.5Z") + '<circle class="b" cx="8" cy="8.8" r="2.4"/>',
        motion: '<circle class="a" cx="5.5" cy="9.5" r="3.6"/><circle class="b" cx="11.8" cy="5" r="2.6"/>' + '<circle class="d" cx="5.5" cy="9.5" r="1"/><circle class="d" cx="11.8" cy="5" r=".9"/>',
        contacts: part("a", "M1.8 6.5H8V13.5H1.8Z") + part("b", "M8 2.5H14.2V9.5H8Z")
    };

    // Joints are told apart by type, everything else by collection.
    window.relationshipIcon = function (name) {
        return '<svg class="icon" viewBox="0 0 16 16" aria-hidden="true">' +
            (SHAPES[name] || SHAPES.constraints) + "</svg>";
    };
})();
