#!/usr/bin/env python3
"""Build a decisions sheet: chaitu answers one option (+ note) per item and presses Submit; the chat gets the answers file.
Shape: meta {options: {key: label}, deck, unit?, built?, kicker?, views?: {flag: label}, defaultView?, groupLabel?}
       items [{id, title?, group?, tag?: {text, tone: ok|warn|bad|info}, sub?, rank? (sort, low first), flags?: [view keys],
               fields: [[label, text, {mono?, lines?}?], ...]}]
Then, in the chat: run `python3 ~/Projects/reviewer/reviewer.py wait <NAME>` as a BACKGROUND command; it exits when he
presses Submit and prints <this folder>/answers.json = {sheet, submitted, answers: {text, answers: {opt: [ids]}, notes, unanswered}}."""
import os, sys
sys.path.insert(0, os.path.expanduser("~/Projects/reviewer"))
from reviewer import write_sheet, publish

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "pick-a-look"

# Speed-Breaker Ahead has three switchable looks (Home -> Look). One becomes the default for every new phone and the
# one in the demo video. Screens: the Live map while driving (laptop, simulated GPS) and the bus drive's page.
options = {"yes": "Make this the default", "no": "Not this one"}
LOOKS = [
    ("vivid", "Vivid", "dark navy, chunky, colourful", {"text": "my pick", "tone": "ok"},
     "Dark map with a bright cream warning card, a big rounded speed number, and a count per kind in its own colour: yellow breakers, red potholes, teal bumps.",
     "Night driving (dark, little glare) and telling hazards apart at a glance: the only look where breaker, pothole and bump each have their own colour.",
     "The most 'app-like' of the three; less serious-looking than Sign."),
    ("cockpit", "Cockpit", "dark, minimal, like a car dashboard", {"text": "calmest", "tone": "info"},
     "Near-black map, thin lines, amber hump icons, one huge speed number in the middle.",
     "The calmest screen at night; nothing competes with the warning card.",
     "Least colour: breakers and other bumps differ only by a thin icon, and the marks are small on the drive page."),
    ("sign", "Sign", "looks like real road signs", {"text": "clearest to judges", "tone": "warn"},
     "Light map, a red-and-white warning triangle on a yellow card, the speed in a red speed-limit ring.",
     "Instantly understood by anyone, judges included, because it borrows Indian traffic-sign shapes.",
     "The white map is bright at night (against the 'night and fog' pitch), and the pothole and breaker icons look almost the same."),
]
items = []
for i, (k, name, sub, tag, what, good, weak) in enumerate(LOOKS):
    items.append({"id": k, "title": name, "sub": sub, "tag": tag, "rank": i,
                  "shots": [[f"img/{k}-live.png", "Live map while driving"], [f"img/{k}-drive.png", "Past drive page"],
                           [f"img/{k}-zoom.png", "Drive map zoomed in"]],
                  "fields": [["What it is", what], ["Good for", good], ["Weak spot", weak]]})

write_sheet(HERE, "custom", "Speed-Breaker Ahead: pick the app's look", items,
            meta={"options": options, "unit": "looks",
                  "deck": "Pick ONE look: it becomes the default for every new phone and the look in the demo video (anyone can "
                          "still switch under Home -> Look). My pick is Vivid: dark enough for night driving and the only look "
                          "that gives breakers, potholes and bumps their own colours. Press 'Make this the default' on one card; "
                          "I will set it and redeploy."})
publish(NAME, HERE)
