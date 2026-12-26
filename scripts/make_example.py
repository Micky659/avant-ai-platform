"""Write examples/options_paper.docx, the draft that the sample check uses.

The paper is invented. It cites the five sample documents and contains seven mistakes on purpose, listed in
PLANTED, so that anyone can see what the checker finds and what it misses.
"""

from __future__ import annotations

from pathlib import Path

import docx
from docx.shared import Pt, RGBColor

OUT = Path(__file__).resolve().parent.parent / "examples" / "options_paper.docx"

PAPER = [
    ("title", "What should Lindenfeld do about shared e-scooters?"),
    ("p", "Options paper for the city council. Example text: the city, the organisations and all figures are invented."),
    ("h", "Summary"),
    ("p", "The 18-month pilot ends this year and the council has to decide what follows it. During the pilot, riders made "
          "4.2 million trips on up to 3,000 vehicles from three operators. After the city introduced 240 mandatory parking "
          "zones, complaints fell by 36 percent. Residents are divided: 44 percent want e-scooters to continue with stricter "
          "rules, and 19 percent are satisfied with the current ones. Some 31 percent of residents support a complete ban if "
          "parking rules are enforced. We recommend a permanent licence with a fleet cap, mandatory parking zones and a lower "
          "speed limit at night."),
    ("break", ""),
    ("h", "What the pilot showed"),
    ("p", "The median trip was 1.9 kilometres long and took 11 minutes. About 38 percent of trips began or ended within 300 "
          "metres of a rail or tram station. E-scooters mostly replaced trips on foot and by public transport. Walking was "
          "replaced in 41 percent of trips and private cars in 29 percent. Riders accepted the parking zones when these were "
          "less than 150 metres apart."),
    ("h", "Safety"),
    ("p", "The University Hospital treated 312 injuries related to e-scooters, or 7.4 per 100,000 trips. Most of them were "
          "head and wrist injuries after falls without another vehicle. First-time riders are at higher risk during their "
          "first five trips. The Road Safety Council supports a full curfew at night rather than a speed limit of 12 km/h. "
          "Most countries limit e-scooters to 20 or 25 km/h."),
    ("break", ""),
    ("h", "What operators need"),
    ("p", "Current vehicles with swappable batteries last more than two years. According to VoltRide, swapping batteries on "
          "the street cut van kilometres per trip by about half. Operators accept fleet caps in principle. Scoota warned that "
          "it would leave the city if the cap fell below 800 vehicles per operator. The Lindenfeld Transport Authority has "
          "signed an agreement on a monthly pass that includes 30 minutes of riding per day."),
    ("h", "What residents think"),
    ("p", "The statistics office surveyed 1,850 residents aged 16 and older in autumn 2025. Mandatory parking zones are "
          "backed by 72 percent and a lower night-time speed limit by 64 percent. A fleet cap has the support of 58 percent. "
          "Residents of Nordhain and Kesselbrunn say that scooters are rarely available near them. Residents over 65 are the "
          "most positive about e-scooters."),
    ("h", "Climate"),
    ("p", "The Energy Agency estimates lifecycle emissions of roughly 35 to 60 grams of CO2 per passenger kilometre. The "
          "pilot saved emissions only in scenarios where more than about 15 percent of trips replaced a car. In the pilot, "
          "that share was 11 percent. Manufacturing causes most of the emissions, and the city paid EUR 1.2 million for "
          "recycling."),
    ("break", ""),
    ("h", "Options"),
    ("table", [("Option", "Description"),
               ("A", "Permanent licence with a fleet cap, mandatory parking zones and a night-time speed limit."),
               ("B", "A second pilot under the current rules."),
               ("C", "Complete ban on shared e-scooters.")]),
    ("h", "Recommendation"),
    ("p", "We recommend option A. It keeps the link to public transport that the evaluation team wants to protect. The "
          "evaluation team also recommends against an outright ban. The licence should require a minimum number of vehicles "
          "in the outer districts, which have the weakest bus connections."),
]

PLANTED = [
    ("complaints fell by 36 percent", "number", "63 percent"),
    ("Some 31 percent of residents support a complete ban", "number in the wrong place", "22 percent; 31 percent want scooters removed"),
    ("private cars in 29 percent", "number in the wrong place", "11 percent; 29 percent is public transport"),
    ("supports a full curfew at night rather than a speed limit", "reversal", "supports the speed limit, not the curfew"),
    ("has signed an agreement on a monthly pass", "overstated", "is negotiating"),
    ("Residents over 65 are the most positive", "reversal", "the most negative"),
    ("the city paid EUR 1.2 million for recycling", "added detail", "in no source"),
]


def build() -> None:
    d = docx.Document()
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Calibri", Pt(11)
    for name in ("Title", "Heading 1"):
        d.styles[name].font.color.rgb = RGBColor(0x17, 0x2A, 0x3A)
    page_break = False
    for kind, body in PAPER:
        if kind == "break":
            page_break = True
        elif kind == "title":
            d.add_heading(body, 0)
        elif kind == "h":
            h = d.add_heading(body, 1)
            if page_break:
                h.paragraph_format.page_break_before = True
            page_break = False
        elif kind == "table":
            t = d.add_table(rows=0, cols=2)
            t.style = "Table Grid"
            for row in body:
                for c, text in zip(t.add_row().cells, row, strict=True):
                    c.text = text
        else:
            d.add_paragraph(body)
    d.core_properties.author = "Avant example"
    d.core_properties.title = PAPER[0][1]
    d.save(str(OUT))
    text = " ".join(b for k, b in PAPER if isinstance(b, str))
    missing = [p for p, *_ in PLANTED if p not in text]
    assert not missing, missing


if __name__ == "__main__":
    build()
    print(OUT)
