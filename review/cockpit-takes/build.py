#!/usr/bin/env python3
"""Cockpit look: three takes that make sections easier to tell apart, beside today's Cockpit. Each take is one CSS
override (<key>.css here) drawn by a design agent and screenshotted on the local app (bus drive data, phone 390 wide)."""
import os, sys
sys.path.insert(0, os.path.expanduser("~/Projects/reviewer"))
from reviewer import write_sheet, publish

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "cockpit-takes"
SCREENS = [("home", "Home"), ("survey", "Survey setup"), ("settings", "Settings"), ("drive", "Past drive page"), ("livemap", "Live map setup")]
options = {"yes": "Use this one", "no": "Not this one"}
TAKES = [
    ("c-instrument", "C · Instrument panel", "like a car's dashboard", {"text": "my pick", "tone": "ok"},
     "Each box has a name plate (its title in a darker strip across the top). Related things sit together in slightly sunken trays: the three stages, each filter group with a small name tab, each day's drives. Buttons look like keys; the one you picked lights up ice-blue. Survey teal, Live map ice-blue and Warn amber as a strip on the left of stage buttons and drives.",
     "The clearest grouping of the three: you can see which things belong together, not only where a section starts. Still feels like Cockpit, engineered rather than decorative.",
     "On the drive page the short explanation and the icon key still float without a box; the sunken trays are subtle on a dim screen."),
    ("a-panels", "A · Panels", "lighter boxes with clear titles", {"text": "runner-up", "tone": "info"},
     "Every box sits on a lighter grey panel with a visible edge and opens with a bright title and a short amber bar. PAST DRIVES gets a line across the page and more space above it. Filters are hollow outlined boxes; content cards are filled, so 'thing you pick' and 'thing you read' look different.",
     "The simplest change: closest to today's Cockpit, just easier to read.",
     "Less colour than B and C; the drive page below the map still reads as one run of chips and tiles."),
    ("b-colour", "B · Colour-coded", "each stage keeps its colour", {"text": "most colour", "tone": "warn"},
     "Survey is teal, Live map ice-blue, Warn amber, everywhere: a solid stripe on the stage cards and on every past drive, a coloured title, a coloured stripe on that stage's setup screen and its Start button. White always means 'selected'.",
     "Telling a survey drive from a map drive without reading anything.",
     "Information boxes have no outline, so groups are separated by colour more than by shape; the Live map Start button is pale and close to the white 'selected' chips."),
    ("baseline", "Today's Cockpit", "for comparison, unchanged", {"text": "today", "tone": "bad"},
     "What the app looks like now.", "", "Sections blend: near-black boxes on a near-black page, small grey headings, filters that look like cards."),
]
items = [{"id": k, "title": t, "sub": sub, "tag": tag, "rank": i,
          "shots": [[f"img/{k}-{s}.png", cap] for s, cap in SCREENS],
          "fields": [["What changes", what], ["Best at", good], ["Weak spot", weak]]}
         for i, (k, t, sub, tag, what, good, weak) in enumerate(TAKES)]
write_sheet(HERE, "custom", "Cockpit: which version makes the sections clear?", items,
            meta={"options": options, "unit": "versions",
                  "deck": "You picked Cockpit but said everything blends together. Three versions fix that in different ways, "
                          "on the same five screens; today's Cockpit is last for comparison. Press 'Use this one' on one card "
                          "(use the note to mix, e.g. 'C, but B's coloured titles'); I'll build it into the app and deploy. "
                          "My pick is C: it shows which things belong together, not only where a section starts."})
publish(NAME, HERE)
